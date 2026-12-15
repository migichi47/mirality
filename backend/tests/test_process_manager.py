import asyncio
import sys

import pytest

from app.services.process_manager import (
    CommandNotApproved,
    ExecutableNotFound,
    ProcessAlreadyRunning,
    ProcessManager,
    UnknownProcess,
)

pytestmark = pytest.mark.anyio

PY = sys.executable


def py(code: str) -> list[str]:
    return [PY, "-u", "-c", code]


@pytest.fixture
async def manager():
    manager = ProcessManager({PY, "definitely-not-installed-tool"}, stop_grace_s=2.0)
    yield manager
    await manager.shutdown()


async def test_run_captures_output_and_exit_code(manager):
    result = await manager.run(
        py("import sys; print('out'); print('err', file=sys.stderr); sys.exit(3)"), timeout=20
    )
    assert result.exit_code == 3
    assert result.stdout.strip() == "out"
    assert result.stderr.strip() == "err"
    assert result.timed_out is False
    assert result.ok is False

    assert (await manager.run(py("print('fine')"), timeout=20)).ok


async def test_run_timeout_stops_the_process_and_keeps_partial_output(manager):
    result = await manager.run(py("import time; print('started'); time.sleep(60)"), timeout=1.5)
    assert result.timed_out is True
    assert result.stdout.strip() == "started"
    assert result.exit_code != 0
    assert result.duration_s < 10


async def test_only_approved_executables_run(manager):
    with pytest.raises(CommandNotApproved):
        await manager.run(["rm", "-rf", "/"], timeout=1)
    with pytest.raises(CommandNotApproved):
        await manager.start("evil", ["bash", "-c", "echo hi"])
    with pytest.raises(CommandNotApproved):
        await manager.run(f"{PY} -c pass", timeout=1)  # a shell string, not an argument list
    with pytest.raises(CommandNotApproved):
        await manager.run([], timeout=1)


async def test_missing_executable_is_reported(manager):
    assert manager.available(PY) is True
    assert manager.available("definitely-not-installed-tool") is False
    assert manager.available("bash") is False  # installed, but not approved
    with pytest.raises(ExecutableNotFound):
        await manager.run(["definitely-not-installed-tool"], timeout=1)


async def test_arguments_are_not_interpreted_by_a_shell(manager, tmp_path):
    marker = tmp_path / "pwned"
    result = await manager.run(
        py("import sys; print(sys.argv[1])") + [f"$(touch {marker}); echo `id` && rm -rf *"], timeout=20
    )
    assert result.stdout.strip() == f"$(touch {marker}); echo `id` && rm -rf *"
    assert not marker.exists()


async def test_managed_process_lifecycle(manager):
    info = await manager.start("worker", py("import time\nprint('ready')\ntime.sleep(60)"))
    assert info.state == "running" and info.pid and info.exit_code is None

    for _ in range(100):
        if manager.output("worker")["stdout"]:
            break
        await asyncio.sleep(0.05)
    assert manager.output("worker")["stdout"] == ["ready"]
    assert [p.name for p in manager.list_processes()] == ["worker"]

    stopped = await manager.stop("worker")
    assert stopped.state == "stopped"
    assert stopped.exit_code is not None
    assert stopped.ended_at is not None
    assert manager.get("worker").state == "stopped"


async def test_duplicate_launch_is_prevented(manager):
    await manager.start("worker", py("import time; time.sleep(60)"))
    with pytest.raises(ProcessAlreadyRunning):
        await manager.start("worker", py("print('again')"))
    await manager.stop("worker")
    again = await manager.start("worker", py("print('again')"))  # allowed once the first has ended
    assert again.state == "running"
    assert (await manager.wait("worker")).state == "exited"


async def test_concurrent_identical_one_shot_commands_are_prevented(manager):
    command = py("import time; time.sleep(1)")
    first = asyncio.create_task(manager.run(command, timeout=20))
    await asyncio.sleep(0.2)
    with pytest.raises(ProcessAlreadyRunning):
        await manager.run(command, timeout=20)
    assert (await first).ok


async def test_exit_codes_are_reported(manager):
    await manager.start("ok", py("print('done')"))
    await manager.start("bad", py("import sys; print('oops', file=sys.stderr); sys.exit(7)"))
    ok, bad = await manager.wait("ok"), await manager.wait("bad")
    assert (ok.state, ok.exit_code) == ("exited", 0)
    assert (bad.state, bad.exit_code) == ("failed", 7)
    assert manager.output("bad")["stderr"] == ["oops"]


async def test_managed_process_timeout(manager):
    await manager.start("slow", py("import time; time.sleep(60)"), timeout=1.0)
    info = await manager.wait("slow")
    assert info.state == "timed_out"
    assert info.timed_out is True
    assert info.exit_code != 0


@pytest.mark.skipif(sys.platform == "win32", reason="POSIX signals")
async def test_stop_escalates_to_kill_when_sigterm_is_ignored():
    manager = ProcessManager({PY}, stop_grace_s=1.0)
    await manager.start(
        "stubborn",
        py("import signal, time\nsignal.signal(signal.SIGTERM, signal.SIG_IGN)\nprint('armed')\ntime.sleep(60)"),
    )
    for _ in range(100):
        if manager.output("stubborn")["stdout"]:
            break
        await asyncio.sleep(0.05)
    info = await manager.stop("stubborn")
    assert info.state == "stopped"
    assert info.exit_code == -9


@pytest.mark.skipif(sys.platform == "win32", reason="POSIX signals")
async def test_interrupt_on_timeout_lets_the_process_exit_cleanly(manager):
    code = "import time\ntry:\n    print('streaming'); time.sleep(60)\nexcept KeyboardInterrupt:\n    print('closed cleanly')"
    result = await manager.run(py(code), timeout=1.5, interrupt_on_timeout=True)
    assert result.timed_out is True
    assert result.stdout.split() == ["streaming", "closed", "cleanly"]
    assert result.exit_code == 0


async def test_unknown_process_and_invalid_names(manager):
    with pytest.raises(UnknownProcess):
        manager.get("nope")
    with pytest.raises(UnknownProcess):
        await manager.stop("nope")
    with pytest.raises(Exception):
        await manager.start("Bad Name!", py("pass"))


async def test_shutdown_stops_everything(manager):
    await manager.start("a", py("import time; time.sleep(60)"))
    await manager.start("b", py("import time; time.sleep(60)"))
    await manager.shutdown()
    assert {p.state for p in manager.list_processes()} == {"stopped"}
