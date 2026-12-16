"""Unit tests for the read-only OpenArm CAN state observer.

These tests use fake SocketCAN sockets only. They prove framing, decoding and
null-versus-measured behavior; they do not require or claim physical hardware.
"""

import struct
from datetime import datetime, timedelta, timezone

import pytest

from app.hardware.openarm_provider import OpenArmHardwareProvider
from app.hardware.physical_can import (
    CANFD_BRS,
    CANFD_MTU,
    OPENARM_PEDESTAL_RIGHT_SPECS,
    ReadOnlyCanObserver,
    decode_frame,
    decode_state_payload,
    encode_state_request,
)
from tests.conftest import FakeRunner, make_can_interface


class FakeCanSocket:
    def __init__(self, frames=(), send_error=None, bind_error=None):
        self.frames = list(frames)
        self.sent = []
        self.closed = False
        self.send_error = send_error
        self.bind_error = bind_error
        self.options = []

    def bind(self, address):
        if self.bind_error:
            raise self.bind_error
        self.address = address

    def setblocking(self, flag):
        self.blocking = flag

    def setsockopt(self, level, optname, value):
        self.options.append((level, optname, value))

    def send(self, data):
        if self.send_error:
            raise self.send_error
        self.sent.append(data)
        return len(data)

    def recv(self, bufsize):
        assert bufsize == CANFD_MTU
        if not self.frames:
            raise BlockingIOError()
        return self.frames.pop(0)

    def close(self):
        self.closed = True


def fd_frame(can_id: int, payload: bytes) -> bytes:
    return struct.pack("=IBB2x64s", can_id, len(payload), CANFD_BRS, payload.ljust(64, b"\0"))


def state_payload(*, status: int, q=0, dq=0, tau=0, t_mos=30, t_rotor=31) -> bytes:
    return bytes((
        status,
        (q >> 8) & 0xFF,
        q & 0xFF,
        (dq >> 4) & 0xFF,
        ((dq & 0xF) << 4) | ((tau >> 8) & 0xF),
        tau & 0xFF,
        t_mos,
        t_rotor,
    ))


def observer_with_socket(sock: FakeCanSocket, **overrides) -> ReadOnlyCanObserver:
    options = {
        "active_refresh": True,
        "min_refresh_interval_s": 0,
        "response_window_s": 0,
        "retry_interval_s": 0,
        "socket_factory": lambda: sock,
    }
    options.update(overrides)
    return ReadOnlyCanObserver("can0", **options)


def test_state_request_encoding_is_read_only_query_frame():
    frame = encode_state_request(1, fd=True)
    can_id, length, flags, payload = struct.unpack("=IBB2x64s", frame)
    assert can_id == 0x7FF
    assert length == 8
    assert flags == CANFD_BRS
    assert payload[:8] == bytes((0x01, 0x00, 0xCC, 0, 0, 0, 0, 0))

    classic = decode_frame(encode_state_request(0x108, fd=False))
    assert classic == (0x7FF, bytes((0x08, 0x01, 0xCC, 0, 0, 0, 0, 0)))


def test_state_payload_decode_matches_upstream_scaling_and_status():
    spec = OPENARM_PEDESTAL_RIGHT_SPECS[0]  # DM8009: ±12.5 rad, ±45 rad/s, ±54 Nm
    decoded = decode_state_payload(spec, state_payload(status=0x11, q=0, dq=0xFFF, tau=0x800))

    assert decoded is not None
    assert decoded.position_rad == pytest.approx(-12.5)
    assert decoded.velocity_rad_s == pytest.approx(45.0)
    assert decoded.torque_nm == pytest.approx(0.0, abs=0.02)
    assert decoded.temperature_mos_c == 30
    assert decoded.temperature_rotor_c == 31
    assert decoded.status == "ENABLED"
    assert decoded.enabled is True
    assert decoded.fault is None
    assert decoded.last_feedback_at is not None


def test_unknown_nibble_is_not_reported_as_motor_fault():
    spec = OPENARM_PEDESTAL_RIGHT_SPECS[0]
    decoded = decode_state_payload(spec, state_payload(status=0x21, q=32768))
    assert decoded is not None
    assert decoded.status == "UNKNOWN"
    assert decoded.enabled is False
    # Unassigned nibbles 0x2-0x7 are not known motor fault codes upstream.
    assert decoded.fault is None

    faulted = decode_state_payload(spec, state_payload(status=0x81, q=32768))
    assert faulted is not None and faulted.fault == "OVERVOLTAGE"


def test_observer_measurements_start_null_and_are_not_confused_with_zero():
    sock = FakeCanSocket()
    observer = observer_with_socket(sock)

    before = observer.snapshot()
    assert before.axes[1].frames == 0
    assert before.axes[1].position_rad is None
    assert before.axes[1].last_feedback_at is None

    observer.poll()
    assert len(sock.sent) == 8
    assert observer.snapshot().axes[1].position_rad is None

    # q=0 is an actual measured minimum, not a missing measurement.
    sock.frames.append(fd_frame(0x11, state_payload(status=0x01, q=0)))
    observer.poll()
    axis = observer.snapshot().axes[1]
    assert axis.frames == 1
    assert axis.position_rad == pytest.approx(-12.5)
    assert axis.position_rad is not None
    assert axis.last_feedback_at is not None


def test_observer_passively_decodes_controller_traffic_without_refresh():
    sock = FakeCanSocket([fd_frame(0x12, state_payload(status=0x12, q=65535))])
    observer = observer_with_socket(sock, active_refresh=False)
    observer.poll()

    assert sock.sent == []
    axis = observer.snapshot().axes[2]
    assert axis.position_rad == pytest.approx(12.5)
    assert axis.enabled is True


def test_observer_recovers_after_bind_error():
    attempts = iter((OSError(19, "No such device"), None))
    socks = [FakeCanSocket(), FakeCanSocket()]

    def factory():
        error = next(attempts, None)
        if error is not None:
            raise error
        return socks.pop(0)

    observer = ReadOnlyCanObserver(
        "can0", retry_interval_s=0, response_window_s=0, socket_factory=factory
    )
    observer.poll()
    assert observer.snapshot().state == "error"
    observer.poll()
    assert observer.snapshot().socket_open is True


def test_observer_socket_errors_are_state_not_exceptions():
    sock = FakeCanSocket(bind_error=OSError(19, "No such device"))
    observer = observer_with_socket(sock)
    observer.poll()
    snapshot = observer.snapshot()
    assert snapshot.socket_open is False
    assert snapshot.state == "error"
    assert "No such device" in (snapshot.error or "")

    sock = FakeCanSocket(send_error=OSError(105, "No buffer space available"))
    observer = observer_with_socket(sock)
    observer.poll()
    snapshot = observer.snapshot()
    assert snapshot.socket_open is False
    assert snapshot.write_errors == 1
    assert "No buffer space" in (snapshot.error or "")


@pytest.mark.anyio
async def test_hardware_provider_never_invents_positions_and_reports_observer_error(hw_settings, tmp_path):
    sysfs = tmp_path / "sys"
    make_can_interface(sysfs)
    sock = FakeCanSocket(bind_error=OSError(19, "No such device"))
    observer = observer_with_socket(sock)
    provider = OpenArmHardwareProvider(
        hw_settings,
        FakeRunner(),
        sysfs_root=sysfs,
        dev_root=tmp_path / "dev",
        require_char_device=False,
        can_observer=observer,
    )

    snapshot = await provider.read_telemetry()
    assert snapshot.measurement_state.value == "error"
    assert "No such device" in (snapshot.measurement_error or "")
    assert len(snapshot.motors) == 8
    assert all(motor.position_rad is None for motor in snapshot.motors.values())
    assert snapshot.motor_feedback_at == {}


@pytest.mark.anyio
async def test_hardware_provider_decodes_real_feedback_and_preserves_stale_timestamp(hw_settings, tmp_path, monkeypatch):
    sysfs = tmp_path / "sys"
    make_can_interface(sysfs)
    frame = fd_frame(0x11, state_payload(status=0x11, q=65535, dq=0, tau=0xFFF))
    sock = FakeCanSocket([frame])
    observer = observer_with_socket(sock)
    provider = OpenArmHardwareProvider(
        hw_settings,
        FakeRunner(),
        sysfs_root=sysfs,
        dev_root=tmp_path / "dev",
        require_char_device=False,
        can_observer=observer,
    )

    snapshot = await provider.read_telemetry()
    j1 = snapshot.motors[1]
    assert snapshot.measurement_state.value == "available"
    assert j1.position_rad == pytest.approx(12.5)
    assert j1.velocity_rad_s == pytest.approx(-45.0)
    assert j1.torque_nm == pytest.approx(54.0)
    assert j1.enabled is True
    assert j1.fault is None
    assert 1 in snapshot.motor_feedback_at

    stale_time = datetime.now(timezone.utc) + timedelta(seconds=hw_settings.physical_can_stale_after_s + 1)
    monkeypatch.setattr("app.hardware.openarm_provider.datetime", type(
        "FrozenDatetime", (datetime,), {"now": staticmethod(lambda tz=None: stale_time)}
    ))
    stale = await provider.read_telemetry()
    assert stale.measurement_state.value == "stale"
    assert stale.motors[1].position_rad == pytest.approx(12.5)
    assert stale.motors[1].responding is False
    assert stale.motor_feedback_at[1] == snapshot.motor_feedback_at[1]


@pytest.mark.anyio
async def test_passive_mode_does_not_launch_second_can_reader(tmp_path):
    from app.core.config import load_settings

    settings = load_settings({
        "MIRALITY_MODE": "hardware",
        "MIRALITY_PHYSICAL_CAN_REFRESH": "false",
    })
    sysfs = tmp_path / "sys"
    make_can_interface(sysfs)
    sock = FakeCanSocket()
    observer = observer_with_socket(sock, active_refresh=False)
    runner = FakeRunner()
    provider = OpenArmHardwareProvider(
        settings,
        runner,
        sysfs_root=sysfs,
        dev_root=tmp_path / "dev",
        require_char_device=False,
        can_observer=observer,
    )

    probe = await provider.probe_motors()
    assert probe.communication.status.value == "unknown"
    assert "Passive CAN listening" in probe.communication.message
    assert sock.sent == []
    assert not any(call[0] == "openarm-can-cli" for call in runner.calls)
