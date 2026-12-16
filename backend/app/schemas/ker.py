"""KER leader-device API models.

Values the backend has not observed are ``None``, never zero. Encoder
channels are leader-side KER measurements — they are NOT follower robot
joint positions.
"""

from datetime import datetime
from enum import StrEnum
from typing import Literal

from pydantic import BaseModel

from app.schemas.hardware import CheckReport


class KerPhase(StrEnum):
    """Coarse user-facing state, derived from the real check outcomes."""

    NOT_CHECKED = "not_checked"
    NOT_DETECTED = "not_detected"
    USB_DETECTED = "usb_detected"
    PERMISSION_DENIED = "permission_denied"
    DEPENDENCIES_MISSING = "dependencies_missing"
    CONNECTED = "connected"               # ping succeeded
    STREAMING = "streaming"               # managed stream, frames flowing
    STREAM_IDLE = "stream_idle"           # managed stream running, no frames yet/stale
    STOPPED = "stopped"                   # stream was stopped by the user
    LOST = "lost"                         # the stream process died unexpectedly
    ERROR = "error"


class KerStreamState(StrEnum):
    STOPPED = "stopped"
    STARTING = "starting"
    RUNNING = "running"
    STOPPING = "stopping"
    FAILED = "failed"


class KerUsbDevice(BaseModel):
    usb_id: str
    name: str | None = None
    sysfs_name: str | None = None
    busnum: int | None = None
    devnum: int | None = None
    dev_node: str | None = None
    # None = the device node could not be probed.
    readable: bool | None = None
    writable: bool | None = None
    accessible: bool | None = None


class KerUsbStatus(BaseModel):
    checked: bool
    checked_at: datetime | None = None
    platform_linux: bool | None = None
    usb_bus_visible: bool | None = None
    lsusb_available: bool = False
    lsusb_saw_device: bool | None = None
    device: KerUsbDevice | None = None
    # A 303a device in another USB mode (e.g. flashing) is not the KER.
    other_m5stack_id: str | None = None
    attached_usb_ids: list[str] = []
    hint: str | None = None


class KerPingResult(BaseModel):
    attempted: bool = False
    ok: bool | None = None
    checked_at: datetime | None = None
    duration_ms: float | None = None
    exit_code: int | None = None
    timed_out: bool = False
    usb_id: str | None = None
    firmware: str | None = None
    hardware: str | None = None
    updated: str | None = None
    packet_size_bytes: int | None = None
    fields: list[dict[str, object]] = []
    firmware_matches: bool | None = None   # vs expected v1.0.0; None = not reported
    error: str | None = None


class KerChannelState(BaseModel):
    id: int          # encoder ID: right arm 1-8, left arm 9-16
    arm: str         # "right" | "left"
    joint: str       # J1..J7, GRIP (J8 trigger), or CH<n>
    angle_deg: float | None


class KerFrame(BaseModel):
    captured_at: datetime
    rate_hz: float
    received: int
    lost: int
    checksum_errors: int
    channels: list[KerChannelState]
    raw: str | None = None


class KerStreamStatus(BaseModel):
    state: KerStreamState = KerStreamState.STOPPED
    pid: int | None = None
    started_at: datetime | None = None
    ended_at: datetime | None = None
    exit_code: int | None = None
    stop_requested: bool = False
    frames_received: int = 0
    rate_hz: float | None = None
    last_frame_at: datetime | None = None
    # True while running but no frame has arrived recently.
    stale: bool = False
    error: str | None = None
    stderr_tail: list[str] = []


class KerStatus(BaseModel):
    device: str = "openarm-ker"
    leader: str = "ker"
    phase: KerPhase
    usb: KerUsbStatus
    ping: KerPingResult
    stream: KerStreamStatus
    telemetry: KerFrame | None
    updated_at: datetime
    hint: str | None = None


class KerDiagnostics(BaseModel):
    generated_at: datetime
    platform_linux: bool
    usb: KerUsbStatus
    checks: list[CheckReport]
    # The backend can only see inside WSL; Windows attachment state is reported
    # as unknown rather than guessed.
    windows_usb_state: str = "unknown"
    setup_notes: list[str] = []


class KerSnapshotMessage(BaseModel):
    type: Literal["ker_snapshot"] = "ker_snapshot"
    status: KerStatus
