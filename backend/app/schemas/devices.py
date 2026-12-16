"""Central workstation device-readiness API models."""

from datetime import datetime
from enum import StrEnum
from typing import Literal

from pydantic import BaseModel

from app.schemas.cameras import CameraDevice
from app.schemas.common import ConnectionState, Mode
from app.schemas.hardware import CheckReport


class DeviceReadinessState(StrEnum):
    NOT_CHECKED = "not_checked"
    NOT_DETECTED = "not_detected"
    CONNECTING = "connecting"
    CONNECTED = "connected"
    READY = "ready"
    STALE = "stale"
    UNAVAILABLE = "unavailable"
    ERROR = "error"


class OverallReadinessState(StrEnum):
    NOT_CONFIGURED = "not_configured"
    NOT_READY = "not_ready"
    PARTIALLY_READY = "partially_ready"
    READY = "ready"


class DeviceCategory(BaseModel):
    id: str
    label: str
    required: bool
    state: DeviceReadinessState
    message: str
    hint: str | None = None
    checks: list[CheckReport] = []


class DeviceReadiness(BaseModel):
    mode: Mode
    simulated: bool
    provider: str
    updated_at: datetime
    overall_state: OverallReadinessState
    physical_observation: DeviceReadinessState
    teleoperation: DeviceReadinessState
    recording: DeviceReadinessState
    ker: DeviceCategory
    can: DeviceCategory
    follower: DeviceCategory
    cameras: DeviceCategory
    controller: DeviceCategory
    camera_devices: list[CameraDevice]
    robot_connection: ConnectionState


class DeviceReadinessMessage(BaseModel):
    type: Literal["device_readiness"] = "device_readiness"
    readiness: DeviceReadiness
