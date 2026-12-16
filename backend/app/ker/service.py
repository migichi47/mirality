"""Coordinates all KER leader-device operations.

One service owns detection, dependency checks, ``openarm-ker-cli ping`` and
the managed ``openarm-ker-cli stream`` subprocess. Everything it reports was
actually observed on this machine — no device state is ever fabricated, in
any operating mode.

Safety: the only KER commands ever launched are the documented read-only
``ping`` and ``stream``. Nothing here can enable torque, move the robot or
write device configuration.
"""

import asyncio
import sys
import time
from collections import deque
from collections.abc import Sequence
from datetime import datetime, timezone
from pathlib import Path
from typing import Callable

from app.core.config import Settings
from app.core.logging import get_logger
from app.hardware.base import CheckOutcome
from app.ker.checks import (
    KER_CLI,
    KER_EXPECTED_FIRMWARE,
    KER_USB_ID,
    UDEV_RULE_PATH,
    USBIPD_HINT,
    KERDependencyChecker,
    KERDeviceDetector,
    KerDetection,
)
from app.ker.parser import parse_ping_output, parse_stream_line
from app.schemas.common import CheckStatus
from app.schemas.hardware import CheckReport
from app.schemas.ker import (
    KerChannelState,
    KerDiagnostics,
    KerFrame,
    KerPingResult,
    KerPhase,
    KerStatus,
    KerStreamState,
    KerStreamStatus,
    KerUsbDevice,
    KerUsbStatus,
)
from app.services.process_manager import (
    CommandResult,
    ExecutableNotFound,
    ProcessAlreadyRunning,
    ProcessError,
    ProcessInfo,
    UnknownProcess,
)

log = get_logger("ker")

STREAM_NAME = "ker-stream"
PING_TIMEOUT_S = 10.0
START_SETTLE_S = 0.8
TICK_S = 1.0
STALE_AFTER_S = 2.0
TAIL_LINES = 30

PHASE_HINTS: dict[KerPhase, str] = {
    KerPhase.NOT_CHECKED: "Run Check device to look for the KER over USB.",
    KerPhase.NOT_DETECTED: USBIPD_HINT,
    KerPhase.PERMISSION_DENIED: "The KER is attached but not accessible. " +
        "Install the udev rule and re-attach the device.",
    KerPhase.DEPENDENCIES_MISSING: "Some KER prerequisites are missing; see the diagnostics checks.",
    KerPhase.USB_DETECTED: "The KER is attached. Run connection test (ping) to verify communication.",
    KerPhase.CONNECTED: "The KER answers. Start encoder streaming, then press the green button on the KER display.",
    KerPhase.STREAMING: "Encoder telemetry is live.",
    KerPhase.STREAM_IDLE: "The stream is open but no encoder frames are arriving. "
        "Press the green button on the KER display to start streaming.",
    KerPhase.STOPPED: "The encoder stream was stopped.",
    KerPhase.LOST: "The stream process ended unexpectedly; check the error and restart it.",
    KerPhase.ERROR: "An unexpected error occurred; see diagnostics.",
}


class KerError(RuntimeError):
    pass


class KerBusy(KerError):
    """A conflicting KER operation is already in progress (HTTP 409)."""


class KerPreconditionFailed(KerError):
    """A required check has not passed (HTTP 503)."""


class KerStreamCrashed(KerError):
    """The stream process exited immediately after start (HTTP 503)."""


def _now() -> datetime:
    return datetime.now(timezone.utc)


def _tail(text: str, lines: int = 6) -> str:
    return "\n".join(text.strip().splitlines()[-lines:])


class KERService:
    def __init__(
        self,
        settings: Settings,
        processes,
        *,
        sysfs_root: Path = Path("/sys"),
        dev_root: Path = Path("/dev"),
        udev_dirs: Sequence[Path] = (Path("/etc/udev/rules.d"), Path("/usr/lib/udev/rules.d")),
        include_roots: Sequence[Path] = (Path("/usr/include"), Path("/usr/local/include")),
        libusb_library_present: Callable[[], bool] | None = None,
        platform: str = sys.platform,
        stale_after_s: float = STALE_AFTER_S,
        settle_s: float = START_SETTLE_S,
    ) -> None:
        self.settings = settings
        self.processes = processes
        self.detector = KERDeviceDetector(
            processes, sysfs_root=sysfs_root, dev_root=dev_root, platform=platform,
            command_timeout_s=settings.command_timeout_s,
        )
        self.checker = KERDependencyChecker(
            processes, self.detector, udev_dirs=udev_dirs, include_roots=include_roots,
            libusb_library_present=libusb_library_present, platform=platform,
        )
        self._stale_after_s = stale_after_s
        self._settle_s = settle_s

        self._usb = KerUsbStatus(checked=False)
        self._ping = KerPingResult()
        self._stream = KerStreamStatus()
        self._telemetry: KerFrame | None = None
        self._stdout_tail: deque[str] = deque(maxlen=TAIL_LINES)
        self._stderr_tail: deque[str] = deque(maxlen=TAIL_LINES)
        self._last_frame_monotonic: float | None = None
        self._stopped_by_user = False
        self._deps_missing: bool | None = None
        self._fatal: str | None = None

        self._version = 0
        self._updated = asyncio.Condition()
        self._op_lock = asyncio.Lock()
        self._tick_task: asyncio.Task | None = None
        self._watch_task: asyncio.Task | None = None

    # -- lifecycle --------------------------------------------------------

    async def start(self) -> None:
        if self._tick_task is not None:
            return
        await self.detect()
        self._tick_task = asyncio.create_task(self._tick_loop(), name="ker-monitor")
        log.info("KER service started", extra={"phase": self._phase().value})

    async def aclose(self) -> None:
        if self._tick_task is not None:
            self._tick_task.cancel()
            self._tick_task = None
        if self._watch_task is not None:
            self._watch_task.cancel()
            self._watch_task = None
        if self._stream.state in (KerStreamState.STARTING, KerStreamState.RUNNING):
            try:
                await self.processes.stop(STREAM_NAME)
            except (UnknownProcess, ProcessError):
                pass

    async def _tick_loop(self) -> None:
        while True:
            await asyncio.sleep(TICK_S)
            try:
                detection = await self.detector.detect(run_lsusb=False)
                self._usb = self._usb_status(detection, previous=self._usb)
                await self._publish()
            except asyncio.CancelledError:
                raise
            except Exception:
                log.exception("KER monitor tick failed")

    # -- snapshots --------------------------------------------------------

    @property
    def version(self) -> int:
        return self._version

    async def _publish(self) -> None:
        async with self._updated:
            self._version += 1
            self._updated.notify_all()

    async def wait_for_update(self, after_version: int) -> KerStatus:
        async with self._updated:
            await self._updated.wait_for(lambda: self._version > after_version)
        return self.snapshot()

    def _stale(self) -> bool:
        if self._stream.state is not KerStreamState.RUNNING:
            return False
        if self._last_frame_monotonic is None:
            return True
        return time.monotonic() - self._last_frame_monotonic > self._stale_after_s

    def _phase(self) -> KerPhase:
        if self._fatal is not None:
            return KerPhase.ERROR
        state = self._stream.state
        if state is KerStreamState.RUNNING:
            if self._stream.frames_received and not self._stale():
                return KerPhase.STREAMING
            return KerPhase.STREAM_IDLE
        if state is KerStreamState.STARTING:
            return KerPhase.STREAM_IDLE
        if state is KerStreamState.STOPPING:
            return KerPhase.STOPPED
        if state is KerStreamState.FAILED:
            return KerPhase.LOST
        if self._stopped_by_user:
            return KerPhase.STOPPED
        if self._ping.ok:
            return KerPhase.CONNECTED
        if not self._usb.checked:
            return KerPhase.NOT_CHECKED
        device = self._usb.device
        if device is not None:
            if device.accessible is False:
                return KerPhase.PERMISSION_DENIED
            if self._deps_missing:
                return KerPhase.DEPENDENCIES_MISSING
            return KerPhase.USB_DETECTED
        return KerPhase.NOT_DETECTED

    def snapshot(self) -> KerStatus:
        stream = self._stream.model_copy(update={
            "stale": self._stale(),
            "stderr_tail": list(self._stderr_tail)[-10:],
        })
        phase = self._phase()
        return KerStatus(
            phase=phase,
            usb=self._usb,
            ping=self._ping,
            stream=stream,
            telemetry=self._telemetry,
            updated_at=_now(),
            hint=PHASE_HINTS.get(phase),
        )

    # -- detection ----------------------------------------------------------

    @staticmethod
    def _usb_status(detection: KerDetection, *, previous: KerUsbStatus | None = None) -> KerUsbStatus:
        device = detection.device
        lsusb_saw = detection.lsusb_saw_device
        if lsusb_saw is None and previous is not None:
            lsusb_saw = previous.lsusb_saw_device
        if device is None:
            hint = USBIPD_HINT
            if detection.platform_linux is False:
                hint = (
                    "The backend must run inside WSL2 Ubuntu 22.04 to see the KER; "
                    "USB devices on Windows are not visible here."
                )
            elif detection.other_m5stack_id is not None:
                hint = (
                    f"An M5Stack device ({detection.other_m5stack_id}) is attached but not in KER USB "
                    "vendor mode. Press RST once on the M5Stack to leave flashing mode."
                )
            elif detection.platform_linux and not detection.usb_bus_visible:
                hint = "No USB bus is visible to Linux. " + USBIPD_HINT
        elif device.accessible is False:
            hint = (
                f"The device node {device.dev_node or '?'} is not readable/writable by this process. "
                f"Install the documented udev rule ({UDEV_RULE_PATH}) and re-attach the KER."
            )
        else:
            hint = None
        return KerUsbStatus(
            checked=True,
            checked_at=_now(),
            platform_linux=detection.platform_linux,
            usb_bus_visible=detection.usb_bus_visible,
            lsusb_available=detection.lsusb_available,
            lsusb_saw_device=lsusb_saw,
            device=(
                KerUsbDevice(
                    usb_id=device.usb_id, name=device.name, sysfs_name=device.sysfs_name,
                    busnum=device.busnum, devnum=device.devnum, dev_node=device.dev_node,
                    readable=device.readable, writable=device.writable,
                    accessible=device.accessible,
                )
                if device is not None
                else None
            ),
            other_m5stack_id=detection.other_m5stack_id,
            attached_usb_ids=list(detection.attached_usb_ids),
            hint=hint,
        )

    async def detect(self) -> KerStatus:
        """Full USB detection (sysfs + lsusb). Updates and returns the status."""
        try:
            detection = await self.detector.detect(run_lsusb=True)
            self._usb = self._usb_status(detection)
            self._stopped_by_user = False
            self._fatal = None
        except Exception as exc:
            self._fatal = f"{type(exc).__name__}: {exc}"
            log.error("KER detection failed", extra={"error": repr(exc)})
        await self._publish()
        return self.snapshot()

    # -- ping ---------------------------------------------------------------

    async def ping(self) -> KerPingResult:
        """Run `openarm-ker-cli ping` once and update state with the real outcome."""
        if self._stream.state in (
            KerStreamState.STARTING, KerStreamState.RUNNING, KerStreamState.STOPPING,
        ):
            raise KerBusy("the managed stream is holding the KER; stop it before pinging")
        try:
            result = await self.processes.run(
                [KER_CLI, "ping"], timeout=PING_TIMEOUT_S, interrupt_on_timeout=True,
            )
        except ExecutableNotFound:
            self._ping = KerPingResult(
                attempted=True, ok=False, checked_at=_now(),
                error="openarm-ker-cli is not installed",
            )
            await self._publish()
            return self._ping
        self._ping = self._ping_result(result)
        if self._ping.ok:
            self._stopped_by_user = False
        await self._publish()
        return self._ping

    @staticmethod
    def _ping_result(result: CommandResult) -> KerPingResult:
        base = dict(
            attempted=True, checked_at=_now(), duration_ms=round(result.duration_s * 1000, 1),
            exit_code=result.exit_code, timed_out=result.timed_out,
        )
        if result.timed_out:
            return KerPingResult(ok=False, error=f"ping timed out after {PING_TIMEOUT_S:.0f}s", **base)
        if result.exit_code != 0:
            return KerPingResult(
                ok=False, error=_tail(result.stderr) or f"exit code {result.exit_code}", **base,
            )
        parsed = parse_ping_output(result.stdout)
        if parsed is None:
            return KerPingResult(
                ok=False, error="ping output could not be parsed",
                fields=[{"raw_tail": _tail(result.stdout)}], **base,
            )
        fw_matches = (
            parsed.firmware == KER_EXPECTED_FIRMWARE if parsed.firmware else None
        )
        return KerPingResult(
            ok=True, usb_id=parsed.usb_id, firmware=parsed.firmware, hardware=parsed.hardware,
            updated=parsed.updated, packet_size_bytes=parsed.packet_size_bytes,
            fields=list(parsed.fields), firmware_matches=fw_matches,
            error=(
                None if fw_matches is not False
                else f"firmware {parsed.firmware} differs from expected {KER_EXPECTED_FIRMWARE}"
            ),
            **base,
        )

    # -- diagnostics ---------------------------------------------------------

    async def diagnostics(self) -> KerDiagnostics:
        """Run every prerequisite check now and report each outcome honestly."""
        try:
            detection = await self.detector.detect(run_lsusb=True)
            self._usb = self._usb_status(detection)
        except Exception as exc:
            log.error("KER detection failed", extra={"error": repr(exc)})
        reports: list[CheckReport] = []
        missing = False
        try:
            for check_id, label, outcome, ms in await self.checker.check_all():
                missing = missing or outcome.status is CheckStatus.FAIL
                reports.append(CheckReport(
                    id=check_id, label=label, status=outcome.status, message=outcome.message,
                    error=outcome.error, hint=outcome.hint, simulated=False,
                    checked_at=_now(), duration_ms=ms,
                    last_success_at=_now() if outcome.status is CheckStatus.PASS else None,
                    details=outcome.details,
                ))
        except Exception as exc:
            self._fatal = f"{type(exc).__name__}: {exc}"
            log.error("KER diagnostics failed", extra={"error": repr(exc)})
        else:
            self._deps_missing = missing
            self._fatal = None
        await self._publish()
        return KerDiagnostics(
            generated_at=_now(),
            platform_linux=self.detector._is_linux,
            usb=self._usb,
            checks=reports,
            windows_usb_state="unknown",
            setup_notes=[
                "Windows attachment state cannot be inspected from inside WSL; check `usbipd list` "
                "in an administrator PowerShell if the KER is not visible here.",
                f"Required udev rule: SUBSYSTEM==\"usb\", ATTRS{{idVendor}}==\"303a\", MODE=\"0666\" "
                f"({UDEV_RULE_PATH}). Reload with `sudo udevadm control --reload-rules && sudo udevadm trigger`.",
                "Privileged setup steps are never run automatically by Mirality.",
            ],
        )

    # -- managed stream --------------------------------------------------------

    def monitor_stream_outcome(self) -> CheckOutcome | None:
        """What the shared monitor's leader_streaming check should report.

        Returns None when no managed stream is running, so the provider falls
        back to its own short probe.
        """
        stream = self._stream
        if stream.state in (KerStreamState.STARTING, KerStreamState.RUNNING):
            if stream.frames_received and not self._stale():
                return CheckOutcome.ok(
                    f"Managed KER stream is live ({stream.rate_hz} Hz)",
                    rate_hz=stream.rate_hz, received=stream.frames_received,
                    channels=len(self._telemetry.channels) if self._telemetry else None,
                    managed=True,
                )
            return CheckOutcome.fail(
                "The managed KER stream is open but no encoder frames are arriving",
                hint="Press the green button on the KER display to start streaming and check "
                "the encoder daisy chain.",
                managed=True,
            )
        if stream.state is KerStreamState.FAILED:
            return CheckOutcome.fail(
                f"The managed KER stream died ({stream.error or 'see stderr'})",
                managed=True,
            )
        return None

    async def start_stream(self) -> KerStreamStatus:
        """Start exactly one managed `openarm-ker-cli stream` process."""
        async with self._op_lock:
            if self._stream.state in (KerStreamState.STARTING, KerStreamState.RUNNING):
                raise KerBusy("the KER stream is already running")
            detection = await self.detector.detect(run_lsusb=False)
            self._usb = self._usb_status(detection, previous=self._usb)
            self._check_stream_preconditions(detection)

            self._telemetry = None
            self._stdout_tail.clear()
            self._stderr_tail.clear()
            self._last_frame_monotonic = None
            self._stopped_by_user = False
            self._stream = KerStreamStatus(state=KerStreamState.STARTING)
            await self._publish()
            try:
                info = await self.processes.start(
                    STREAM_NAME, [KER_CLI, "stream"],
                    on_stdout=self._on_stream_line, on_stderr=self._on_stream_stderr,
                )
            except ProcessAlreadyRunning as exc:
                self._stream = KerStreamStatus(state=KerStreamState.STOPPED)
                await self._publish()
                raise KerBusy(str(exc)) from exc
            except ExecutableNotFound as exc:
                self._stream = KerStreamStatus(
                    state=KerStreamState.FAILED, error="openarm-ker-cli is not installed",
                )
                await self._publish()
                raise KerPreconditionFailed(str(exc)) from exc

            self._stream = KerStreamStatus(
                state=KerStreamState.RUNNING, pid=info.pid, started_at=info.started_at,
            )
            await self._publish()
            self._watch_task = asyncio.create_task(self._watch_process(), name="ker-stream-watch")

            # Give the process a moment to fail fast (device busy, permission...)
            deadline = time.monotonic() + self._settle_s
            while time.monotonic() < deadline:
                if self._stream.state is KerStreamState.FAILED:
                    break
                await asyncio.sleep(0.05)
            if self._stream.state is KerStreamState.FAILED:
                raise KerStreamCrashed(self._stream.error or "the stream exited immediately")
            return self._stream

    def _check_stream_preconditions(self, detection: KerDetection) -> None:
        if not detection.platform_linux:
            raise KerPreconditionFailed(
                "the KER stream requires Linux; this backend is not running inside WSL2"
            )
        if detection.device is None:
            raise KerPreconditionFailed(f"the KER ({KER_USB_ID}) is not attached to WSL. {USBIPD_HINT}")
        if detection.device.accessible is not True:
            raise KerPreconditionFailed(
                f"the current process cannot access the KER device node "
                f"({detection.device.dev_node or 'unknown'}). Install the udev rule and re-attach."
            )
        if not self.processes.available(KER_CLI):
            raise KerPreconditionFailed("openarm-ker-cli is not installed")

    async def stop_stream(self) -> KerStreamStatus:
        async with self._op_lock:
            if self._stream.state not in (KerStreamState.STARTING, KerStreamState.RUNNING):
                raise KerBusy("no KER stream is running")
            self._stream = self._stream.model_copy(update={"state": KerStreamState.STOPPING})
            await self._publish()
            try:
                info = await self.processes.stop(STREAM_NAME)
            except UnknownProcess as exc:
                raise KerError(f"the stream process is not tracked: {exc}") from exc
            self._stopped_by_user = True
            self._stream = KerStreamStatus(
                state=KerStreamState.STOPPED, pid=info.pid, started_at=info.started_at,
                ended_at=info.ended_at, exit_code=info.exit_code, stop_requested=True,
                frames_received=self._stream.frames_received,
                rate_hz=self._stream.rate_hz, last_frame_at=self._stream.last_frame_at,
            )
            await self._publish()
            return self._stream

    async def _watch_process(self) -> None:
        try:
            info: ProcessInfo = await self.processes.wait(STREAM_NAME)
        except (UnknownProcess, asyncio.CancelledError):
            return
        except Exception:
            log.exception("KER stream watch failed")
            return
        if self._stream.state is KerStreamState.STOPPED:
            return  # stop_stream already recorded the final state
        # "stopped" is the supervised state for a user-requested termination.
        user_stopped = info.state == "stopped" or self._stream.state is KerStreamState.STOPPING
        if user_stopped or info.exit_code == 0:
            self._stream = self._stream.model_copy(update={
                "state": KerStreamState.STOPPED, "ended_at": info.ended_at,
                "exit_code": info.exit_code, "stop_requested": user_stopped,
            })
            self._stopped_by_user = self._stopped_by_user or user_stopped
        else:
            error = _tail("\n".join(self._stderr_tail)) or f"exit code {info.exit_code}"
            log.warning(
                "KER stream ended unexpectedly",
                extra={"exit_code": info.exit_code, "error": error},
            )
            self._stream = self._stream.model_copy(update={
                "state": KerStreamState.FAILED, "ended_at": info.ended_at,
                "exit_code": info.exit_code, "error": error,
            })
        await self._publish()

    def _on_stream_line(self, line: str) -> None:
        frame = parse_stream_line(line)
        if frame is None:
            self._stdout_tail.append(line)
            return
        self._last_frame_monotonic = time.monotonic()
        self._telemetry = KerFrame(
            captured_at=_now(),
            rate_hz=frame.rate_hz, received=frame.received, lost=frame.lost,
            checksum_errors=frame.checksum_errors,
            channels=[KerChannelState(**vars(ch)) for ch in frame.channels],
            raw=line,
        )
        self._stream = self._stream.model_copy(update={
            "frames_received": self._stream.frames_received + 1,
            "rate_hz": frame.rate_hz,
            "last_frame_at": self._telemetry.captured_at,
        })
        try:
            asyncio.get_running_loop().create_task(self._publish())
        except RuntimeError:
            pass

    def _on_stream_stderr(self, line: str) -> None:
        self._stderr_tail.append(line)
