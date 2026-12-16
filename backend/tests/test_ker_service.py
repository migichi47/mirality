"""KERService: detection, ping, managed stream lifecycle — all with fakes."""

import asyncio
from collections.abc import Sequence
from datetime import datetime, timezone

import pytest

from app.ker.service import (
    STREAM_NAME,
    KERService,
    KerBusy,
    KerPreconditionFailed,
    KerStreamCrashed,
)
from app.schemas.common import ProcessInfo
from app.schemas.ker import KerPhase, KerStreamState
from app.services.process_manager import (
    CommandResult,
    ExecutableNotFound,
    ProcessAlreadyRunning,
    UnknownProcess,
)
from tests.conftest import make_usb_device, result

pytestmark = pytest.mark.anyio

PING_TEXT = """OpenArm KER   USB 303a:4002

  Firmware   v1.0.0
  Hardware   KER-v1.0.0
  Updated    2026-05-25

  Stream packet   73 bytes  (2 header + 70 payload + 1 checksum)
"""

ANGLES = ["0.10", "1.23", "-2.50", "0.00", "45.00", "nan", "3.30", "-0.75"] * 2
FRAME_LINE = f"249.8Hz recv=480 lost=0 badsum=0 angles={ANGLES!r}"


class FakeProcesses:
    """Stand-in for ProcessManager with a scriptable managed process."""

    def __init__(self, results=None, executables=()) -> None:
        self.results = results or {}
        self.executables = set(executables)
        self.calls: list[tuple[str, ...]] = []
        self.managed: dict[str, dict] = {}

    def available(self, executable: str) -> bool:
        return executable in self.executables

    async def run(self, argv: Sequence[str], *, timeout: float, interrupt_on_timeout: bool = False) -> CommandResult:
        self.calls.append(tuple(argv))
        if argv[0] not in self.executables:
            raise ExecutableNotFound(f"{argv[0]!r} was not found on this system")
        return self.results.get(tuple(argv), result())

    async def start(self, name, argv, *, env=None, timeout=None, on_stdout=None, on_stderr=None):
        if argv[0] not in self.executables:
            raise ExecutableNotFound(f"{argv[0]!r} was not found on this system")
        rec = self.managed.get(name)
        if rec and rec["running"]:
            raise ProcessAlreadyRunning(f"process {name!r} is already running")
        self.managed[name] = {
            "argv": tuple(argv), "on_stdout": on_stdout, "on_stderr": on_stderr,
            "running": True, "exit_code": None, "stop_requested": False,
            "started_at": datetime.now(timezone.utc), "ended_at": None,
            "event": asyncio.Event(),
        }
        return self._info(name)

    def _info(self, name: str) -> ProcessInfo:
        rec = self.managed[name]
        state = (
            "running" if rec["running"]
            else "stopped" if rec["stop_requested"]
            else "exited" if rec["exit_code"] == 0 else "failed"
        )
        return ProcessInfo(
            name=name, argv=list(rec["argv"]), state=state, pid=4321,
            exit_code=rec["exit_code"], timed_out=False,
            started_at=rec["started_at"], ended_at=rec["ended_at"],
        )

    def emit(self, name: str, line: str, *, stderr: bool = False) -> None:
        callback = self.managed[name]["on_stderr" if stderr else "on_stdout"]
        if callback is not None:
            callback(line)

    def finish(self, name: str, exit_code: int = 1) -> None:
        rec = self.managed[name]
        rec["running"] = False
        rec["exit_code"] = exit_code
        rec["ended_at"] = datetime.now(timezone.utc)
        rec["event"].set()

    async def stop(self, name: str) -> ProcessInfo:
        if name not in self.managed:
            raise UnknownProcess(name)
        rec = self.managed[name]
        rec["running"] = False
        rec["stop_requested"] = True
        rec["exit_code"] = -15
        rec["ended_at"] = datetime.now(timezone.utc)
        rec["event"].set()
        return self._info(name)

    async def wait(self, name: str) -> ProcessInfo:
        if name not in self.managed:
            raise UnknownProcess(name)
        await self.managed[name]["event"].wait()
        return self._info(name)

    def get(self, name: str) -> ProcessInfo:
        if name not in self.managed:
            raise UnknownProcess(name)
        return self._info(name)

    def output(self, name: str, *, tail: int = 100) -> dict[str, list[str]]:
        return {"stdout": [], "stderr": []}

    async def shutdown(self) -> None:
        for name in self.managed:
            if self.managed[name]["running"]:
                await self.stop(name)


def make_ker_device(sysfs, dev_root):
    entry = make_usb_device(sysfs, "1-2", "303a", "4002", "M5Stack CoreS3")
    (entry / "busnum").write_text("1\n")
    (entry / "devnum").write_text("7\n")
    node = dev_root / "bus" / "usb" / "001" / "007"
    node.parent.mkdir(parents=True, exist_ok=True)
    node.touch()
    return node


def make_service(settings, processes, tmp_path, **kwargs) -> KERService:
    return KERService(
        settings, processes,
        sysfs_root=tmp_path / "sys", dev_root=tmp_path / "dev",
        udev_dirs=[tmp_path / "udev"], include_roots=[tmp_path / "include"],
        libusb_library_present=lambda: True, platform="linux", settle_s=kwargs.pop("settle_s", 0.01), **kwargs,
    )


async def test_initial_status_is_not_detected(hw_settings, tmp_path):
    service = make_service(hw_settings, FakeProcesses(executables={"lsusb"}), tmp_path)
    await service.start()
    try:
        status = service.snapshot()
        assert status.phase is KerPhase.NOT_DETECTED
        assert status.usb.checked is True
        assert status.usb.device is None
        assert status.ping.attempted is False
        assert status.stream.state is KerStreamState.STOPPED
        assert status.telemetry is None
    finally:
        await service.aclose()


async def test_detect_finds_device(hw_settings, tmp_path):
    make_ker_device(tmp_path / "sys", tmp_path / "dev")
    processes = FakeProcesses(executables={"lsusb"})
    service = make_service(hw_settings, processes, tmp_path)
    status = await service.detect()
    assert status.phase is KerPhase.USB_DETECTED
    assert status.usb.device.usb_id == "303a:4002"
    assert status.usb.device.accessible is True


async def test_detect_permission_denied(hw_settings, tmp_path):
    node = make_ker_device(tmp_path / "sys", tmp_path / "dev")
    node.chmod(0o000)
    service = make_service(hw_settings, FakeProcesses(), tmp_path)
    status = await service.detect()
    assert status.phase is KerPhase.PERMISSION_DENIED
    assert "udev" in (status.usb.hint or "").lower()


async def test_ping_success(hw_settings, tmp_path):
    make_ker_device(tmp_path / "sys", tmp_path / "dev")
    processes = FakeProcesses(
        {("openarm-ker-cli", "ping"): result(PING_TEXT)},
        executables={"lsusb", "openarm-ker-cli"},
    )
    service = make_service(hw_settings, processes, tmp_path)
    ping = await service.ping()
    assert ping.ok is True
    assert ping.usb_id == "303a:4002"
    assert ping.firmware == "v1.0.0"
    assert ping.hardware == "KER-v1.0.0"
    assert ping.firmware_matches is True
    assert service.snapshot().phase is KerPhase.CONNECTED


async def test_ping_failure_and_timeout(hw_settings, tmp_path):
    make_ker_device(tmp_path / "sys", tmp_path / "dev")
    processes = FakeProcesses(
        {("openarm-ker-cli", "ping"): result(
            stderr="Error: no response from the device.\n  - is it powered and enumerated?  (lsusb | grep 303a)\n",
            exit_code=1,
        )},
        executables={"lsusb", "openarm-ker-cli"},
    )
    service = make_service(hw_settings, processes, tmp_path)
    ping = await service.ping()
    assert ping.ok is False
    assert "no response" in ping.error

    processes.results[("openarm-ker-cli", "ping")] = result(timed_out=True, exit_code=None)
    ping = await service.ping()
    assert ping.ok is False and ping.timed_out is True


async def test_ping_missing_executable(hw_settings, tmp_path):
    make_ker_device(tmp_path / "sys", tmp_path / "dev")
    service = make_service(hw_settings, FakeProcesses(executables={"lsusb"}), tmp_path)
    ping = await service.ping()
    assert ping.ok is False
    assert "not installed" in ping.error


async def test_ping_malformed_output(hw_settings, tmp_path):
    make_ker_device(tmp_path / "sys", tmp_path / "dev")
    processes = FakeProcesses(
        {("openarm-ker-cli", "ping"): result("totally unexpected\n")},
        executables={"openarm-ker-cli"},
    )
    service = make_service(hw_settings, processes, tmp_path)
    ping = await service.ping()
    assert ping.ok is False
    assert "could not be parsed" in ping.error


async def test_ping_firmware_mismatch_is_flagged(hw_settings, tmp_path):
    make_ker_device(tmp_path / "sys", tmp_path / "dev")
    processes = FakeProcesses(
        {("openarm-ker-cli", "ping"): result(PING_TEXT.replace("v1.0.0", "v9.9.9", 1))},
        executables={"openarm-ker-cli"},
    )
    service = make_service(hw_settings, processes, tmp_path)
    ping = await service.ping()
    assert ping.ok is True
    assert ping.firmware_matches is False
    assert "v9.9.9" in ping.error


async def test_stream_start_requires_device(hw_settings, tmp_path):
    service = make_service(hw_settings, FakeProcesses(executables={"openarm-ker-cli"}), tmp_path)
    with pytest.raises(KerPreconditionFailed):
        await service.start_stream()


async def test_stream_lifecycle(hw_settings, tmp_path):
    make_ker_device(tmp_path / "sys", tmp_path / "dev")
    processes = FakeProcesses(executables={"lsusb", "openarm-ker-cli"})
    service = make_service(hw_settings, processes, tmp_path)

    stream = await service.start_stream()
    assert stream.state is KerStreamState.RUNNING
    assert processes.managed[STREAM_NAME]["argv"] == ("openarm-ker-cli", "stream")
    assert service.snapshot().phase is KerPhase.STREAM_IDLE  # no frames yet

    with pytest.raises(KerBusy):
        await service.start_stream()
    with pytest.raises(KerBusy):
        await service.ping()

    processes.emit(STREAM_NAME, FRAME_LINE)
    await asyncio.sleep(0)
    status = service.snapshot()
    assert status.phase is KerPhase.STREAMING
    assert status.telemetry is not None
    assert status.telemetry.rate_hz == 249.8
    assert status.telemetry.received == 480
    assert len(status.telemetry.channels) == 16
    assert status.telemetry.channels[5].angle_deg is None  # 'nan' channel
    assert status.telemetry.channels[7].joint == "GRIP"
    assert status.telemetry.channels[8].arm == "left"
    assert status.stream.frames_received == 1

    stream = await service.stop_stream()
    assert stream.state is KerStreamState.STOPPED
    await asyncio.sleep(0)
    assert service.snapshot().phase is KerPhase.STOPPED
    with pytest.raises(KerBusy):
        await service.stop_stream()


async def test_stream_process_crash(hw_settings, tmp_path):
    make_ker_device(tmp_path / "sys", tmp_path / "dev")
    processes = FakeProcesses(executables={"openarm-ker-cli"})
    service = make_service(hw_settings, processes, tmp_path, stale_after_s=0.05)

    await service.start_stream()
    processes.emit(STREAM_NAME, "Error: cannot connect: claimed by another process", stderr=True)
    processes.finish(STREAM_NAME, exit_code=1)
    for _ in range(100):
        if service.snapshot().stream.state is KerStreamState.FAILED:
            break
        await asyncio.sleep(0.02)

    status = service.snapshot()
    assert status.stream.state is KerStreamState.FAILED
    assert status.phase is KerPhase.LOST
    assert "cannot connect" in (status.stream.error or "")


async def test_stream_start_immediate_crash(hw_settings, tmp_path):
    make_ker_device(tmp_path / "sys", tmp_path / "dev")

    class CrashingProcesses(FakeProcesses):
        async def start(self, name, argv, **kwargs):
            info = await super().start(name, argv, **kwargs)
            self.finish(name, exit_code=1)
            return info

    processes = CrashingProcesses(executables={"openarm-ker-cli"})
    service = make_service(hw_settings, processes, tmp_path, settle_s=0.02)
    with pytest.raises(KerStreamCrashed):
        await service.start_stream()


async def test_stale_telemetry(hw_settings, tmp_path):
    make_ker_device(tmp_path / "sys", tmp_path / "dev")
    processes = FakeProcesses(executables={"openarm-ker-cli"})
    service = make_service(hw_settings, processes, tmp_path, stale_after_s=0.05)

    await service.start_stream()
    processes.emit(STREAM_NAME, FRAME_LINE)
    await asyncio.sleep(0)
    assert service.snapshot().phase is KerPhase.STREAMING
    await asyncio.sleep(0.1)
    status = service.snapshot()
    assert status.phase is KerPhase.STREAM_IDLE
    assert status.stream.stale is True


async def test_aclose_stops_running_stream(hw_settings, tmp_path):
    make_ker_device(tmp_path / "sys", tmp_path / "dev")
    processes = FakeProcesses(executables={"openarm-ker-cli"})
    service = make_service(hw_settings, processes, tmp_path)
    await service.start()
    await service.start_stream()
    await service.aclose()
    assert processes.managed[STREAM_NAME]["running"] is False
    assert processes.managed[STREAM_NAME]["stop_requested"] is True


async def test_monitor_stream_outcome(hw_settings, tmp_path):
    make_ker_device(tmp_path / "sys", tmp_path / "dev")
    processes = FakeProcesses(executables={"openarm-ker-cli"})
    service = make_service(hw_settings, processes, tmp_path)

    assert service.monitor_stream_outcome() is None
    await service.start_stream()
    outcome = service.monitor_stream_outcome()
    assert outcome.status.value == "fail" and "green button" in outcome.hint
    processes.emit(STREAM_NAME, FRAME_LINE)
    await asyncio.sleep(0)
    outcome = service.monitor_stream_outcome()
    assert outcome.status.value == "pass"
    assert outcome.details["managed"] is True
    await service.aclose()


async def test_diagnostics_reports_every_check(hw_settings, tmp_path):
    (tmp_path / "udev").mkdir()
    (tmp_path / "udev" / "99-m5stack.rules").write_text(
        'SUBSYSTEM=="usb", ATTRS{idVendor}=="303a", MODE="0666"\n'
    )
    (tmp_path / "include" / "libusb-1.0").mkdir(parents=True)
    (tmp_path / "include" / "libusb-1.0" / "libusb.h").touch()
    make_ker_device(tmp_path / "sys", tmp_path / "dev")
    processes = FakeProcesses(executables={"lsusb", "openarm-ker-cli"})
    service = make_service(hw_settings, processes, tmp_path)

    diag = await service.diagnostics()
    ids = [check.id for check in diag.checks]
    assert ids == [
        "platform", "lsusb", "usb_enumeration", "libusb", "ker_cli",
        "python_env", "udev_rule", "device_permissions",
    ]
    assert all(check.status == "pass" for check in diag.checks)
    assert diag.platform_linux is True
    assert diag.windows_usb_state == "unknown"
    assert service.snapshot().phase is KerPhase.USB_DETECTED
