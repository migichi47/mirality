"""Real-hardware provider, exercised against a fake sysfs tree and canned CLI output.

These tests prove the provider's logic and its refusal to invent results.
They do NOT prove it works against a physical OpenArm.
"""

import json

import pytest

from app.hardware.base import HardwareProvider
from app.hardware.openarm_provider import OpenArmHardwareProvider, parse_show_param
from app.schemas.common import CheckStatus, ConnectionState
from app.services.connection_monitor import ConnectionMonitor
from tests.conftest import FakeRunner, make_can_interface, make_usb_device, result

pytestmark = pytest.mark.anyio

FORBIDDEN = {
    "enable", "disable", "monitor", "diagnose", "discover", "can_configure",
    "set_zero", "write_param", "change_id", "change_baud", "clear_error",
}


def ip_json(flags=("NOARP", "UP", "LOWER_UP", "ECHO"), state="ERROR-ACTIVE") -> str:
    return json.dumps([{
        "ifname": "can0",
        "flags": list(flags),
        "operstate": "UP",
        "link_type": "can",
        "linkinfo": {
            "info_kind": "can",
            "info_data": {
                "ctrlmode": ["FD"],
                "state": state,
                "restart_ms": 100,
                "bittiming": {"bitrate": 1000000},
                "data_bittiming": {"bitrate": 5000000},
            },
        },
    }])


def show_param_output(responding: set[int]) -> str:
    """Mirrors openarm_can motor_read_param_commands.cpp output."""
    out = [">>> Connecting to can0 (FD Mode)...", ">>> Querying all registers for 8 motors. Please wait..."]
    for motor_id in range(1, 9):
        out += [
            "", "==================================================",
            f" MOTOR ID: 0x{motor_id:x} (Response ID: 0x{motor_id + 0x10:x})",
            "==================================================",
        ]
        if motor_id not in responding:
            out += ["  [!] NO RESPONSE FROM MOTOR - possible causes:", "      - CAN cable not connected"]
            continue
        out += [
            f"{'Parameter':<30}{'R/W':<5}{'Type':<10}{'Range':<20}Value",
            "-" * 80,
            f"{'Master ID':<30}{'RW':<5}{'uint32':<10}{'[0, 0x7FF]':<20}{motor_id + 0x10}",
            f"{'Motor (ESC) ID':<30}{'RW':<5}{'uint32':<10}{'[0, 0x7FF]':<20}{motor_id}",
            f"{'Control Mode':<30}{'RW':<5}{'uint32':<10}{'[0, 4]':<20}1 (MIT)",
        ]
    return "\n".join(out) + "\n"


def make_provider(settings, tmp_path, runner, **kwargs) -> OpenArmHardwareProvider:
    dev = tmp_path / "dev"
    dev.mkdir(exist_ok=True)
    return OpenArmHardwareProvider(
        settings, runner, sysfs_root=tmp_path / "sys", dev_root=dev,
        platform="linux", require_char_device=False, **kwargs,
    )


def checks_of(snapshot):
    return {check.id: check for check in snapshot.diagnostics.checks}


def test_parse_show_param():
    parsed = parse_show_param(show_param_output({1, 2, 3}))
    assert sorted(parsed) == [1, 2, 3, 4, 5, 6, 7, 8]
    assert parsed[1] == {"responded": True, "control_mode": "1 (MIT)"}
    assert parsed[4] == {"responded": False, "control_mode": None}
    assert parse_show_param("garbage") == {}


async def test_nothing_attached_reports_disconnected_never_simulated(hw_settings, tmp_path):
    runner = FakeRunner()  # no tools installed either
    provider = make_provider(hw_settings, tmp_path, runner)
    snapshot = await ConnectionMonitor(provider, hw_settings).run_cycle()

    assert snapshot.status.mode == "hardware"
    assert snapshot.status.simulated is False
    assert snapshot.status.robot.connection is ConnectionState.DISCONNECTED
    assert snapshot.status.robot.calibrated is None and snapshot.status.robot.enabled is None
    assert snapshot.status.leader.connected is False
    assert snapshot.status.cameras.right is False and snapshot.status.cameras.left is False
    assert snapshot.diagnostics.tools == {
        "ip": False, "lsusb": False, "openarm-can-cli": False, "openarm-ker-cli": False,
    }

    checks = checks_of(snapshot)
    assert checks["can_adapter"].status is CheckStatus.FAIL
    assert checks["can_interface"].status is CheckStatus.FAIL
    assert "usbipd" in checks["can_adapter"].hint
    assert not any(check.simulated for check in checks.values())
    assert not any(c.status is CheckStatus.PASS for c in checks.values() if c.id != "backend")
    assert runner.calls == []  # nothing was executed without an interface


async def test_adapter_alone_is_not_a_connected_robot(hw_settings, tmp_path):
    """USB adapter + UP interface, but motors do not answer."""
    sysfs = tmp_path / "sys"
    usb = make_usb_device(sysfs, "1-1", "1d50", "606f", "candleLight USB to CAN adapter")
    net = make_can_interface(sysfs)
    (net / "device").symlink_to(usb, target_is_directory=True)
    runner = FakeRunner({"ip": result(ip_json()), "openarm-can-cli": result(show_param_output(set()))})

    snapshot = await ConnectionMonitor(make_provider(hw_settings, tmp_path, runner), hw_settings).run_cycle()
    checks = checks_of(snapshot)
    assert checks["can_adapter"].status is CheckStatus.PASS
    assert checks["can_adapter"].details["usb_id"] == "1d50:606f"
    assert checks["can_interface"].status is CheckStatus.PASS
    assert checks["can_state"].status is CheckStatus.PASS
    assert checks["can_state"].details["data_bitrate"] == 5000000
    assert checks["motor_communication"].status is CheckStatus.FAIL
    assert snapshot.status.robot.connection is ConnectionState.DISCONNECTED
    assert snapshot.status.robot.motors.responding is False


async def test_all_motors_answering_is_connected(hw_settings, tmp_path):
    make_can_interface(tmp_path / "sys")
    runner = FakeRunner({"ip": result(ip_json()), "openarm-can-cli": result(show_param_output(set(range(1, 9))))})
    snapshot = await ConnectionMonitor(make_provider(hw_settings, tmp_path, runner), hw_settings).run_cycle()

    assert snapshot.status.simulated is False
    assert snapshot.status.robot.connection is ConnectionState.CONNECTED
    assert snapshot.status.robot.motors.responding is True
    # Connected is not ready: calibration / torque state stay unknown.
    assert snapshot.status.robot.calibrated is None and snapshot.status.robot.enabled is None
    assert ("openarm-can-cli", "-i", "can0", "show_param") in runner.calls


async def test_some_motors_answering_is_partial(hw_settings, tmp_path):
    make_can_interface(tmp_path / "sys")
    runner = FakeRunner({"ip": result(ip_json()), "openarm-can-cli": result(show_param_output({1, 2, 3, 4}))})
    snapshot = await ConnectionMonitor(make_provider(hw_settings, tmp_path, runner), hw_settings).run_cycle()

    assert snapshot.status.robot.connection is ConnectionState.PARTIAL
    assert snapshot.status.robot.motors.missing_ids == [5, 6, 7, 8]
    assert checks_of(snapshot)["motor_discovery"].status is CheckStatus.FAIL


async def test_missing_openarm_cli_is_unknown_with_install_hint(hw_settings, tmp_path):
    make_can_interface(tmp_path / "sys")
    runner = FakeRunner({"ip": result(ip_json())})
    snapshot = await ConnectionMonitor(make_provider(hw_settings, tmp_path, runner), hw_settings).run_cycle()

    check = checks_of(snapshot)["motor_communication"]
    assert check.status is CheckStatus.UNKNOWN
    assert "not installed" in check.message
    assert "openarm-can-utils" in check.hint
    assert snapshot.status.robot.connection is ConnectionState.UNKNOWN
    assert snapshot.status.robot.motors.responding is None


@pytest.mark.parametrize("ip_output, expected_text", [
    (ip_json(flags=("NOARP", "ECHO")), "administratively down"),
    (ip_json(state="BUS-OFF"), "BUS-OFF"),
    (ip_json(flags=("NOARP", "UP", "ECHO")), "no carrier"),
])
async def test_interface_not_operational(hw_settings, tmp_path, ip_output, expected_text):
    make_can_interface(tmp_path / "sys")
    runner = FakeRunner({"ip": result(ip_output), "openarm-can-cli": result(show_param_output(set(range(1, 9))))})
    snapshot = await ConnectionMonitor(make_provider(hw_settings, tmp_path, runner), hw_settings).run_cycle()

    checks = checks_of(snapshot)
    assert checks["can_state"].status is CheckStatus.FAIL
    assert expected_text in checks["can_state"].message
    assert checks["motor_communication"].status is CheckStatus.SKIPPED
    assert snapshot.status.robot.connection is ConnectionState.DISCONNECTED
    assert not any(call[0] == "openarm-can-cli" for call in runner.calls)


async def test_show_param_failure_is_reported(hw_settings, tmp_path):
    make_can_interface(tmp_path / "sys")
    runner = FakeRunner({
        "ip": result(ip_json()),
        "openarm-can-cli": result(stderr="✗ System Error: Failed to bind\n", exit_code=1),
    })
    snapshot = await ConnectionMonitor(make_provider(hw_settings, tmp_path, runner), hw_settings).run_cycle()
    check = checks_of(snapshot)["motor_communication"]
    assert check.status is CheckStatus.FAIL
    assert "Failed to bind" in check.error


async def test_active_probes_can_be_disabled(tmp_path):
    from app.core.config import load_settings

    settings = load_settings({"MIRALITY_MODE": "hardware", "MIRALITY_ACTIVE_PROBES": "false"})
    sysfs = tmp_path / "sys"
    make_can_interface(sysfs)
    make_usb_device(sysfs, "1-2", "303a", "4002", "KER")
    runner = FakeRunner({"ip": result(ip_json()), "openarm-can-cli": result(), "openarm-ker-cli": result()})
    snapshot = await ConnectionMonitor(make_provider(settings, tmp_path, runner), settings).run_cycle()

    assert [call[0] for call in runner.calls] == ["ip"]
    assert snapshot.status.robot.connection is ConnectionState.UNKNOWN
    assert snapshot.status.leader.connected is True
    assert snapshot.status.leader.streaming is None


async def test_ker_detection_and_streaming(hw_settings, tmp_path):
    sysfs = tmp_path / "sys"
    make_usb_device(sysfs, "usb1", "1d6b", "0002", "root hub")
    make_usb_device(sysfs, "1-2", "303a", "4002", "KER")
    stream = "\n".join(
        f"{rate}Hz recv={recv} lost=0 badsum=0 angles={['0.10'] * 16}" for rate, recv in (("0.0", 1), ("249.8", 480))
    )
    runner = FakeRunner({"openarm-ker-cli": result(stream, exit_code=None, timed_out=True)})
    snapshot = await ConnectionMonitor(make_provider(hw_settings, tmp_path, runner), hw_settings).run_cycle()

    checks = checks_of(snapshot)
    assert checks["leader_device"].status is CheckStatus.PASS
    assert checks["leader_streaming"].status is CheckStatus.PASS
    assert checks["leader_streaming"].details["rate_hz"] == 249.8
    assert checks["leader_streaming"].details["channels"] == 16
    assert ("openarm-ker-cli", "stream") in runner.calls


async def test_ker_attached_but_silent(hw_settings, tmp_path):
    make_usb_device(tmp_path / "sys", "1-2", "303a", "4002", "KER")
    runner = FakeRunner({"openarm-ker-cli": result("", exit_code=None, timed_out=True)})
    snapshot = await ConnectionMonitor(make_provider(hw_settings, tmp_path, runner), hw_settings).run_cycle()
    assert snapshot.status.leader.connected is True
    assert snapshot.status.leader.streaming is False
    assert "green button" in checks_of(snapshot)["leader_streaming"].hint


async def test_m5stack_in_flashing_mode_is_not_a_ker(hw_settings, tmp_path):
    make_usb_device(tmp_path / "sys", "1-2", "303a", "1001", "USB JTAG/serial debug unit")
    provider = make_provider(hw_settings, tmp_path, FakeRunner())
    outcome = await provider.check_leader_device()
    assert outcome.status is CheckStatus.FAIL
    assert "303a:1001" in outcome.message


async def test_cameras(hw_settings, tmp_path):
    provider = make_provider(hw_settings, tmp_path, FakeRunner())
    (tmp_path / "dev" / "camera_wrist_right").touch()
    (tmp_path / "dev" / "video0").touch()
    right, left = await provider.check_camera("right"), await provider.check_camera("left")
    assert right.status is CheckStatus.PASS
    assert "capture not verified" in right.message
    assert left.status is CheckStatus.FAIL
    assert left.details["video_devices"] == 1


async def test_non_linux_platform_fails_every_check(hw_settings, tmp_path):
    provider = OpenArmHardwareProvider(hw_settings, FakeRunner(), platform="win32")
    snapshot = await ConnectionMonitor(provider, hw_settings).run_cycle()
    assert snapshot.status.robot.connection is ConnectionState.DISCONNECTED
    assert "requires Linux" in checks_of(snapshot)["can_interface"].message


async def test_expensive_probes_are_rate_limited(hw_settings, tmp_path):
    make_can_interface(tmp_path / "sys")
    runner = FakeRunner({"ip": result(ip_json()), "openarm-can-cli": result(show_param_output(set(range(1, 9))))})
    monitor = ConnectionMonitor(make_provider(hw_settings, tmp_path, runner), hw_settings)

    def probes() -> int:
        return sum(call[0] == "openarm-can-cli" for call in runner.calls)

    for _ in range(3):
        snapshot = await monitor.run_cycle()
    assert probes() == 1  # interface state is re-read every cycle, the motor probe is not
    assert sum(call[0] == "ip" for call in runner.calls) == 3
    assert snapshot.status.robot.connection is ConnectionState.CONNECTED

    await monitor.run_cycle(force_probes=True)
    assert probes() == 2


async def test_monitoring_only_issues_read_only_commands(hw_settings, tmp_path):
    sysfs = tmp_path / "sys"
    make_can_interface(sysfs)
    make_usb_device(sysfs, "1-2", "303a", "4002", "KER")
    runner = FakeRunner({
        "ip": result(ip_json()),
        "openarm-can-cli": result(show_param_output(set(range(1, 9)))),
        "openarm-ker-cli": result("", exit_code=None, timed_out=True),
    })
    monitor = ConnectionMonitor(make_provider(hw_settings, tmp_path, runner), hw_settings)
    for _ in range(3):
        await monitor.run_cycle(force_probes=True)

    assert runner.calls
    for call in runner.calls:
        assert not FORBIDDEN.intersection(call), call
        assert "sudo" not in call
        if call[0] == "ip":
            assert call[1:5] == ("-details", "-json", "link", "show")


async def test_provider_refuses_non_read_only_can_commands(hw_settings, tmp_path):
    provider = make_provider(hw_settings, tmp_path, FakeRunner({"openarm-can-cli": result()}))
    for subcommand in ("enable", "monitor", "set_zero", "write_param"):
        with pytest.raises(RuntimeError):
            await provider._run(["openarm-can-cli", "-i", "can0", subcommand], timeout=1)


async def test_a_crashing_check_becomes_a_failure_not_a_crash(hw_settings):
    class Exploding(HardwareProvider):
        name, simulated = "exploding", False

        async def check_can_adapter(self):
            raise OSError("boom")

        check_can_interface = check_can_state = probe_motors = check_can_adapter
        check_leader_device = probe_leader_streaming = readiness = check_can_adapter

        async def check_camera(self, side):
            raise OSError("boom")

    snapshot = await ConnectionMonitor(Exploding(), hw_settings).run_cycle()
    check = checks_of(snapshot)["can_adapter"]
    assert check.status is CheckStatus.FAIL
    assert "boom" in check.error
    assert snapshot.status.robot.connection is ConnectionState.DISCONNECTED
