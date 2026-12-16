"""Runtime operating-mode and control-session API models."""

from datetime import datetime
from enum import StrEnum
from typing import Literal

from pydantic import BaseModel

from app.schemas.common import Mode


class OperatingMode(StrEnum):
    MUJOCO = "mujoco"
    HARDWARE = "hardware"


class OperatingModeRequest(BaseModel):
    mode: OperatingMode


class TeleoperationState(StrEnum):
    NOT_CONFIGURED = "not_configured"
    UNAVAILABLE = "unavailable"
    READY = "ready"
    STARTING = "starting"
    ACTIVE = "active"
    STOPPING = "stopping"
    ERROR = "error"


class TeleoperationStatus(BaseModel):
    state: TeleoperationState
    available: bool
    reason: str
    active_session_id: str | None = None
    started_at: datetime | None = None
    leader_last_data_at: datetime | None = None
    follower_last_measured_at: datetime | None = None
    controller_health: str | None = None
    faults: list[str] = []


class OperatingModeStatus(BaseModel):
    active_mode: Mode
    startup_mode: Mode
    provider: str
    simulated: bool
    switching: bool
    can_control_physical: bool
    teleoperation: TeleoperationStatus
    last_switch_at: datetime | None = None
    error: str | None = None


class OperatingModeResponse(BaseModel):
    ok: bool
    message: str
    status: OperatingModeStatus


class TeleoperationActionResponse(BaseModel):
    ok: bool
    message: str
    status: TeleoperationStatus
