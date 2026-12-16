"""Supervised execution of approved external programs.

Rules enforced here:
- only executables on the approved list can be launched;
- commands are argument lists and are never passed through a shell;
- nothing in the HTTP API accepts a command line.

``run`` is for short one-shot commands (returns captured output).
``start``/``stop`` are for long-running processes (Dora dataflows, training
jobs) that later milestones will launch.
"""

import asyncio
import os
import re
import shutil
import signal
import time
from collections import deque
from collections.abc import Callable, Iterable, Mapping, Sequence
from dataclasses import dataclass, field
from datetime import datetime, timezone

from app.core.logging import get_logger
from app.schemas.common import ProcessInfo

log = get_logger("process")

_IS_POSIX = os.name == "posix"
_MAX_CAPTURE_BYTES = 1_000_000
_NAME_RE = re.compile(r"[a-z0-9][a-z0-9_.-]{0,63}")
_SIGNALS = (
    {"interrupt": signal.SIGINT, "terminate": signal.SIGTERM, "kill": signal.SIGKILL} if _IS_POSIX else {}
)


class ProcessError(RuntimeError):
    pass


class CommandNotApproved(ProcessError):
    pass


class ExecutableNotFound(ProcessError):
    pass


class ProcessAlreadyRunning(ProcessError):
    pass


class UnknownProcess(ProcessError):
    pass


@dataclass(frozen=True)
class CommandResult:
    argv: tuple[str, ...]
    exit_code: int | None
    stdout: str
    stderr: str
    timed_out: bool
    duration_s: float

    @property
    def ok(self) -> bool:
        return self.exit_code == 0 and not self.timed_out


@dataclass
class _Managed:
    name: str
    argv: tuple[str, ...]
    proc: asyncio.subprocess.Process
    started_at: datetime
    stdout: deque[str]
    stderr: deque[str]
    supervisor: asyncio.Task | None = None
    ended_at: datetime | None = None
    exit_code: int | None = None
    timed_out: bool = False
    stop_requested: bool = False
    pumps: list[asyncio.Task] = field(default_factory=list)

    @property
    def running(self) -> bool:
        return self.ended_at is None

    @property
    def state(self) -> str:
        if self.running:
            return "running"
        if self.timed_out:
            return "timed_out"
        if self.stop_requested:
            return "stopped"
        return "exited" if self.exit_code == 0 else "failed"

    def info(self) -> ProcessInfo:
        return ProcessInfo(
            name=self.name,
            argv=list(self.argv),
            state=self.state,
            pid=self.proc.pid,
            exit_code=self.exit_code,
            timed_out=self.timed_out,
            started_at=self.started_at,
            ended_at=self.ended_at,
        )


def _now() -> datetime:
    return datetime.now(timezone.utc)


async def _read_capped(stream: asyncio.StreamReader | None) -> str:
    if stream is None:
        return ""
    chunks: list[bytes] = []
    size = 0
    while chunk := await stream.read(65536):
        if size < _MAX_CAPTURE_BYTES:
            chunks.append(chunk[: _MAX_CAPTURE_BYTES - size])
        size += len(chunk)
    return b"".join(chunks).decode("utf-8", errors="replace")


class ProcessManager:
    def __init__(self, approved: Iterable[str], *, max_output_lines: int = 500, stop_grace_s: float = 5.0) -> None:
        self._approved = frozenset(approved)
        self._max_output_lines = max_output_lines
        self._stop_grace_s = stop_grace_s
        self._managed: dict[str, _Managed] = {}
        self._active_runs: set[tuple[str, ...]] = set()

    # -- validation -----------------------------------------------------

    def available(self, executable: str) -> bool:
        return executable in self._approved and shutil.which(executable) is not None

    def _validate(self, argv: Sequence[str]) -> tuple[str, ...]:
        if isinstance(argv, (str, bytes)) or not argv:
            raise CommandNotApproved("command must be a non-empty argument list, not a string")
        if not all(isinstance(arg, str) and "\x00" not in arg for arg in argv):
            raise CommandNotApproved("command arguments must be strings")
        if argv[0] not in self._approved:
            raise CommandNotApproved(f"executable {argv[0]!r} is not on the approved list")
        return tuple(argv)

    @staticmethod
    def _resolve(executable: str) -> str:
        path = shutil.which(executable)
        if path is None:
            raise ExecutableNotFound(f"{executable!r} was not found on this system")
        return path

    async def _spawn(self, argv: tuple[str, ...], env: Mapping[str, str] | None) -> asyncio.subprocess.Process:
        executable = self._resolve(argv[0])
        return await asyncio.create_subprocess_exec(
            executable,
            *argv[1:],
            stdin=asyncio.subprocess.DEVNULL,
            stdout=asyncio.subprocess.PIPE,
            stderr=asyncio.subprocess.PIPE,
            env={**os.environ, **env} if env else None,
            start_new_session=_IS_POSIX,
        )

    # -- signalling -----------------------------------------------------

    @staticmethod
    def _signal(proc: asyncio.subprocess.Process, action: str) -> None:
        if proc.returncode is not None:
            return
        try:
            if _IS_POSIX:
                os.killpg(proc.pid, _SIGNALS[action])
            elif action == "kill":
                proc.kill()
            else:
                proc.terminate()
        except ProcessLookupError:
            pass

    async def _terminate(self, proc: asyncio.subprocess.Process, *, grace_s: float, interrupt: bool = False) -> None:
        """Ask the process to exit, then kill it if it ignores the request."""
        if proc.returncode is not None:
            return
        self._signal(proc, "interrupt" if interrupt else "terminate")
        try:
            await asyncio.wait_for(proc.wait(), grace_s)
        except asyncio.TimeoutError:
            self._signal(proc, "kill")
            await proc.wait()

    # -- one-shot commands ----------------------------------------------

    async def run(
        self,
        argv: Sequence[str],
        *,
        timeout: float,
        env: Mapping[str, str] | None = None,
        interrupt_on_timeout: bool = False,
    ) -> CommandResult:
        """Run a command to completion and capture its output.

        A command that exceeds ``timeout`` is stopped and reported with
        ``timed_out=True`` (output captured so far is kept).
        """
        command = self._validate(argv)
        if command in self._active_runs:
            raise ProcessAlreadyRunning(f"{' '.join(command)} is already running")
        self._active_runs.add(command)
        started = time.monotonic()
        proc: asyncio.subprocess.Process | None = None
        try:
            proc = await self._spawn(command, env)
            out_task = asyncio.create_task(_read_capped(proc.stdout))
            err_task = asyncio.create_task(_read_capped(proc.stderr))
            timed_out = False
            try:
                await asyncio.wait_for(proc.wait(), timeout)
            except asyncio.TimeoutError:
                timed_out = True
                await self._terminate(proc, grace_s=min(self._stop_grace_s, 2.0), interrupt=interrupt_on_timeout)
            done, pending = await asyncio.wait({out_task, err_task}, timeout=2.0)
            for task in pending:
                task.cancel()
            result = CommandResult(
                argv=command,
                exit_code=proc.returncode,
                stdout=out_task.result() if out_task in done else "",
                stderr=err_task.result() if err_task in done else "",
                timed_out=timed_out,
                duration_s=time.monotonic() - started,
            )
            log.debug(
                "command finished",
                extra={"argv": list(command), "exit_code": result.exit_code, "timed_out": timed_out,
                       "duration_s": round(result.duration_s, 3)},
            )
            return result
        finally:
            self._active_runs.discard(command)
            if proc is not None and proc.returncode is None:
                self._signal(proc, "kill")

    # -- managed long-running processes ---------------------------------

    async def start(
        self,
        name: str,
        argv: Sequence[str],
        *,
        env: Mapping[str, str] | None = None,
        timeout: float | None = None,
        on_stdout: Callable[[str], None] | None = None,
        on_stderr: Callable[[str], None] | None = None,
    ) -> ProcessInfo:
        """Start a supervised long-running process.

        ``on_stdout``/``on_stderr`` are optional synchronous callbacks invoked
        with each complete output line as it arrives (the lines are also kept
        in the ring buffers for ``output()``).
        """
        if not _NAME_RE.fullmatch(name):
            raise ProcessError(f"invalid process name {name!r}")
        command = self._validate(argv)
        existing = self._managed.get(name)
        if existing is not None and existing.running:
            raise ProcessAlreadyRunning(f"process {name!r} is already running (pid {existing.proc.pid})")

        proc = await self._spawn(command, env)
        managed = _Managed(
            name=name,
            argv=command,
            proc=proc,
            started_at=_now(),
            stdout=deque(maxlen=self._max_output_lines),
            stderr=deque(maxlen=self._max_output_lines),
        )
        managed.pumps = [
            asyncio.create_task(self._pump(proc.stdout, managed.stdout, on_stdout)),
            asyncio.create_task(self._pump(proc.stderr, managed.stderr, on_stderr)),
        ]
        managed.supervisor = asyncio.create_task(self._supervise(managed, timeout))
        self._managed[name] = managed
        log.info("process started", extra={"process_name": name, "argv": list(command), "pid": proc.pid})
        return managed.info()

    @staticmethod
    async def _pump(
        stream: asyncio.StreamReader | None,
        sink: deque[str],
        on_line: Callable[[str], None] | None = None,
    ) -> None:
        if stream is None:
            return
        while True:
            try:
                line = await stream.readline()
            except ValueError:  # line longer than the stream limit
                continue
            if not line:
                return
            text = line.decode("utf-8", errors="replace").rstrip("\r\n")
            sink.append(text)
            if on_line is not None:
                try:
                    on_line(text)
                except Exception:
                    log.exception("process output callback failed")

    async def _supervise(self, managed: _Managed, timeout: float | None) -> None:
        try:
            await asyncio.wait_for(managed.proc.wait(), timeout)
        except asyncio.TimeoutError:
            managed.timed_out = True
            await self._terminate(managed.proc, grace_s=self._stop_grace_s)
        await asyncio.wait(managed.pumps, timeout=2.0)
        for pump in managed.pumps:
            pump.cancel()
        managed.exit_code = managed.proc.returncode
        managed.ended_at = _now()
        log.info(
            "process ended",
            extra={"process_name": managed.name, "exit_code": managed.exit_code, "state": managed.state},
        )

    def _get(self, name: str) -> _Managed:
        try:
            return self._managed[name]
        except KeyError:
            raise UnknownProcess(f"no managed process named {name!r}") from None

    async def stop(self, name: str, *, grace_s: float | None = None) -> ProcessInfo:
        managed = self._get(name)
        if managed.running:
            managed.stop_requested = True
            await self._terminate(managed.proc, grace_s=self._stop_grace_s if grace_s is None else grace_s)
            if managed.supervisor is not None:
                await managed.supervisor
        return managed.info()

    async def wait(self, name: str) -> ProcessInfo:
        managed = self._get(name)
        if managed.supervisor is not None:
            await managed.supervisor
        return managed.info()

    def get(self, name: str) -> ProcessInfo:
        return self._get(name).info()

    def list_processes(self) -> list[ProcessInfo]:
        return [managed.info() for managed in self._managed.values()]

    def output(self, name: str, *, tail: int = 100) -> dict[str, list[str]]:
        managed = self._get(name)
        return {"stdout": list(managed.stdout)[-tail:], "stderr": list(managed.stderr)[-tail:]}

    async def shutdown(self) -> None:
        for name, managed in self._managed.items():
            if managed.running:
                await self.stop(name)
