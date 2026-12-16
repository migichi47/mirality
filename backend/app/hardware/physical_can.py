"""Read-only SocketCAN observer for Damiao/OpenArm state frames.

This module implements only the state-request/state-response part of the
OpenArm CAN protocol. It deliberately does not use the high-level
``openarm_can`` object API because ``init_gripper_motor()`` writes a control
mode parameter. Nothing here enables torque, writes parameters, calibrates,
zeros, or sends a motion command.

Protocol facts verified against upstream ``openarm_can``:

* state request: CAN id 0x7FF, data ``[motor_id_lo, motor_id_hi, 0xCC, 0...]``
* state response: CAN id ``0x10 + motor_id``, 8 data bytes
* D0 high nibble: motor status/error; D1-D2 position; D3-D4 velocity;
  D4-D5 torque; D6 MOS temperature; D7 rotor temperature
"""

from __future__ import annotations

import socket
import struct
import time
from dataclasses import dataclass, field
from datetime import datetime, timezone
from pathlib import Path
from types import TracebackType
from typing import Protocol

CANFD_MTU = 72
CAN_MTU = 16
CANFD_BRS = 0x01
CAN_ERR_FLAG = 0x20000000
CAN_SFF_MASK = 0x7FF
STATE_REQUEST_CAN_ID = 0x7FF
STATE_REQUEST_BYTE = 0xCC

# Linux constants. Python exposes some of them only on Linux builds.
AF_CAN = getattr(socket, "AF_CAN", 29)
SOCK_RAW = getattr(socket, "SOCK_RAW", 3)
CAN_RAW = getattr(socket, "CAN_RAW", 1)
SOL_CAN_RAW = 101
CAN_RAW_FD_FRAMES = 5

MOTOR_ERROR_NAMES = {
    0x0: "DISABLED",
    0x1: "ENABLED",
    0x8: "OVERVOLTAGE",
    0x9: "UNDERVOLTAGE",
    0xA: "OVERCURRENT",
    0xB: "MOS_OVERHEAT",
    0xC: "COIL_OVERHEAT",
    0xD: "COMMUNICATION_LOST",
    0xE: "OVERLOAD",
}
MOTOR_ERROR_THRESHOLD = 0x8


@dataclass(frozen=True)
class MotorSpec:
    """CAN identity and fixed decoder limits for one motor."""

    motor_id: int
    motor_type: str
    p_max: float
    v_max: float
    t_max: float

    @property
    def response_can_id(self) -> int:
        return 0x10 + self.motor_id


# openarm_driver's bundled openarm_pedestal.yaml, mirrored here so telemetry
# does not initialize the control-oriented driver. Pedestal joint offsets are
# all zero in that configuration.
MOTOR_TYPES: dict[str, tuple[float, float, float]] = {
    "DM4310": (12.5, 30.0, 10.0),
    "DM4340": (12.5, 10.0, 28.0),
    "DM8009": (12.5, 45.0, 54.0),
}

OPENARM_PEDESTAL_RIGHT_SPECS = tuple(
    MotorSpec(
        motor_id=i + 1,
        motor_type=motor_type,
        p_max=MOTOR_TYPES[motor_type][0],
        v_max=MOTOR_TYPES[motor_type][1],
        t_max=MOTOR_TYPES[motor_type][2],
    )
    for i, motor_type in enumerate(
        ("DM8009", "DM8009", "DM4340", "DM4340", "DM4310", "DM4310", "DM4310", "DM4310")
    )
)


@dataclass
class AxisObservation:
    """Latest values actually decoded from a motor response.

    Every measurement starts as None. In particular, the upstream motor class's
    initial zero state is never treated as a measurement here.
    """

    frames: int = 0
    malformed_frames: int = 0
    position_rad: float | None = None
    velocity_rad_s: float | None = None
    torque_nm: float | None = None
    temperature_mos_c: float | None = None
    temperature_rotor_c: float | None = None
    status_code: int | None = None
    status: str | None = None
    enabled: bool | None = None
    fault: str | None = None
    last_feedback_at: datetime | None = None

    def copy(self) -> "AxisObservation":
        return AxisObservation(**self.__dict__)


@dataclass(frozen=True)
class CanObservation:
    """Point-in-time copy of the observer."""

    interface: str
    socket_open: bool
    active_refresh: bool
    state: str  # connecting | listening | error | disabled
    error: str | None
    axes: dict[int, AxisObservation] = field(default_factory=dict)
    refresh_requests: int = 0
    write_errors: int = 0
    last_poll_at: datetime | None = None


class CanSocketLike(Protocol):
    def bind(self, address: tuple[str]) -> None: ...
    def setblocking(self, flag: bool) -> None: ...
    def setsockopt(self, level: int, optname: int, value: int) -> None: ...
    def send(self, data: bytes) -> int: ...
    def recv(self, bufsize: int) -> bytes: ...
    def close(self) -> None: ...


def _uint_to_double(value: int, minimum: float, maximum: float, bits: int) -> float:
    span = maximum - minimum
    return value / ((1 << bits) - 1) * span + minimum


def encode_state_request(motor_id: int, *, fd: bool) -> bytes:
    """Encode one read-only Damiao state refresh request as a SocketCAN frame."""
    payload = bytes((motor_id & 0xFF, (motor_id >> 8) & 0xFF, STATE_REQUEST_BYTE, 0, 0, 0, 0, 0))
    if fd:
        return struct.pack("=IBB2x64s", STATE_REQUEST_CAN_ID, len(payload), CANFD_BRS, payload.ljust(64, b"\0"))
    return struct.pack("=IB3x8s", STATE_REQUEST_CAN_ID, len(payload), payload)


def decode_frame(frame: bytes) -> tuple[int, bytes] | None:
    """Decode a classic or FD SocketCAN frame into ``(can_id, payload)``."""
    if len(frame) == CAN_MTU:
        can_id, dlc, payload = struct.unpack("=IB3x8s", frame)
        return can_id, payload[:dlc]
    if len(frame) >= CANFD_MTU:
        can_id, length, _flags, payload = struct.unpack("=IBB2x64s", frame[:CANFD_MTU])
        return can_id, payload[:length]
    return None


def decode_state_payload(spec: MotorSpec, payload: bytes) -> AxisObservation | None:
    """Decode one Damiao STATE response payload.

    Returns None for a malformed frame. Position/velocity/torque scaling is the
    implementation in upstream ``CanPacketDecoder::parse_motor_state_data``.
    """
    if len(payload) < 8:
        return None
    error_code = payload[0] >> 4
    q_uint = (payload[1] << 8) | payload[2]
    dq_uint = (payload[3] << 4) | (payload[4] >> 4)
    tau_uint = ((payload[4] & 0x0F) << 8) | payload[5]
    status = MOTOR_ERROR_NAMES.get(error_code, "UNKNOWN")
    fault = status if error_code >= MOTOR_ERROR_THRESHOLD else None
    return AxisObservation(
        frames=1,
        position_rad=_uint_to_double(q_uint, -spec.p_max, spec.p_max, 16),
        velocity_rad_s=_uint_to_double(dq_uint, -spec.v_max, spec.v_max, 12),
        torque_nm=_uint_to_double(tau_uint, -spec.t_max, spec.t_max, 12),
        temperature_mos_c=float(payload[6]),
        temperature_rotor_c=float(payload[7]),
        status_code=error_code,
        status=status,
        enabled=error_code == 0x1,
        fault=fault,
        last_feedback_at=datetime.now(timezone.utc),
    )


class ReadOnlyCanObserver:
    """One backend-owned, conservative read-only CAN observer.

    ``poll()`` sends at most one refresh burst per ``min_refresh_interval_s``
    when active refresh is enabled, then drains currently queued response
    frames. Passive controller traffic is decoded the same way. The object is
    synchronous by design; the provider serializes calls and moves them off the
    event loop.
    """

    def __init__(
        self,
        interface: str,
        motor_specs: tuple[MotorSpec, ...] = OPENARM_PEDESTAL_RIGHT_SPECS,
        *,
        active_refresh: bool = True,
        min_refresh_interval_s: float = 0.05,
        response_window_s: float = 0.015,
        retry_interval_s: float = 2.0,
        sysfs_root: Path = Path("/sys"),
        socket_factory=None,
    ) -> None:
        self.interface = interface
        self.motor_specs = motor_specs
        self.active_refresh = active_refresh
        self.min_refresh_interval_s = min_refresh_interval_s
        self.response_window_s = response_window_s
        self.retry_interval_s = retry_interval_s
        self._sysfs_root = sysfs_root
        self._socket_factory = socket_factory or (lambda: socket.socket(AF_CAN, SOCK_RAW, CAN_RAW))
        self._socket: CanSocketLike | None = None
        self._fd = True
        self._next_open_attempt = 0.0
        self._next_refresh = 0.0
        self._error: str | None = None
        self._axes = {spec.motor_id: AxisObservation() for spec in motor_specs}
        self._refresh_requests = 0
        self._write_errors = 0
        self._last_poll_at: datetime | None = None


    def _interface_is_fd(self) -> bool:
        try:
            mtu_path = self._sysfs_root / "class" / "net" / self.interface / "mtu"
            return mtu_path.read_text().strip() == str(CANFD_MTU)
        except OSError:
            # OpenArm's normal configuration is CAN-FD. If the interface is
            # absent the bind will fail anyway; if sysfs is restricted the FD
            # socket still receives classic frames.
            return True

    def _open(self) -> bool:
        now = time.monotonic()
        if now < self._next_open_attempt:
            return False
        self._next_open_attempt = now + self.retry_interval_s
        sock = None
        try:
            sock = self._socket_factory()
            self._fd = self._interface_is_fd()
            if self._fd:
                sock.setsockopt(SOL_CAN_RAW, CAN_RAW_FD_FRAMES, 1)
            sock.bind((self.interface,))
            sock.setblocking(False)
        except Exception as exc:  # socket errors differ by platform/errno
            self._error = f"{type(exc).__name__}: {exc}"
            if sock is not None:
                try:
                    sock.close()
                except Exception:
                    pass
            self._socket = None
            return False
        self._socket = sock
        self._error = None
        return True

    def _close_socket(self) -> None:
        sock, self._socket = self._socket, None
        if sock is not None:
            try:
                sock.close()
            except Exception:
                pass

    def close(self) -> None:
        self._close_socket()

    def __enter__(self) -> "ReadOnlyCanObserver":
        return self

    def __exit__(
        self,
        exc_type: type[BaseException] | None,
        exc: BaseException | None,
        tb: TracebackType | None,
    ) -> None:
        self.close()

    def _send_refreshes(self, now: float) -> None:
        if not self.active_refresh or now < self._next_refresh or self._socket is None:
            return
        for spec in self.motor_specs:
            try:
                self._socket.send(encode_state_request(spec.motor_id, fd=self._fd))
                self._refresh_requests += 1
            except OSError as exc:
                self._write_errors += 1
                self._error = f"{type(exc).__name__}: {exc}"
                self._close_socket()
                return
        self._next_refresh = now + self.min_refresh_interval_s

    def _handle_frame(self, frame: bytes) -> None:
        decoded = decode_frame(frame)
        if decoded is None:
            return
        can_id, payload = decoded
        if can_id & CAN_ERR_FLAG:
            return
        can_id &= CAN_SFF_MASK
        spec = next((item for item in self.motor_specs if item.response_can_id == can_id), None)
        if spec is None:
            return
        parsed = decode_state_payload(spec, payload)
        axis = self._axes[spec.motor_id]
        if parsed is None:
            axis.malformed_frames += 1
            return
        parsed.frames = axis.frames + 1
        parsed.malformed_frames = axis.malformed_frames
        self._axes[spec.motor_id] = parsed

    def poll(self) -> None:
        """Run one conservative refresh/receive cycle. Never raises for I/O."""
        self._last_poll_at = datetime.now(timezone.utc)
        if self._socket is None and not self._open():
            return
        assert self._socket is not None
        now = time.monotonic()
        self._send_refreshes(now)
        if self._socket is None:
            return

        # Upstream examples use roughly 10 ms before receiving. This small,
        # fixed window keeps the telemetry loop predictable without spinning.
        if self.active_refresh and self.response_window_s > 0:
            time.sleep(self.response_window_s)

        for _ in range(128):
            try:
                frame = self._socket.recv(CANFD_MTU)
            except (BlockingIOError, InterruptedError):
                break
            except OSError as exc:
                self._error = f"{type(exc).__name__}: {exc}"
                self._close_socket()
                break
            if not frame:
                break
            self._handle_frame(frame)

    def snapshot(self) -> CanObservation:
        if self._socket is None:
            state = "error" if self._error else ("disabled" if not self.active_refresh else "connecting")
        else:
            state = "listening"
        return CanObservation(
            interface=self.interface,
            socket_open=self._socket is not None,
            active_refresh=self.active_refresh,
            state=state,
            error=self._error,
            axes={motor_id: axis.copy() for motor_id, axis in self._axes.items()},
            refresh_requests=self._refresh_requests,
            write_errors=self._write_errors,
            last_poll_at=self._last_poll_at,
        )
