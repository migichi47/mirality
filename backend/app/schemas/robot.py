"""Robot state, telemetry and simulation schemas.

Every field is nullable where a provider cannot verify it. ``source`` always
says whether a value is simulated, physical or simply unavailable.
"""

from datetime import datetime
from enum import StrEnum
from typing import Literal

from pydantic import BaseModel, Field, field_validator

from app.schemas.common import (
    CalibrationState,
    ConnectionState,
    MeasurementState,
    Mode,
    OperationalState,
    TelemetrySource,
)


class CanTelemetry(BaseModel):
    interface: str
    exists: bool | None
    up: bool | None
    state: str | None = None
    fd: bool | None = None
    bitrate: int | None = None
    data_bitrate: int | None = None
    restart_ms: int | None = None
    last_success_at: datetime | None = None
    error: str | None = None
    source: TelemetrySource = TelemetrySource.UNAVAILABLE


class CameraTelemetry(BaseModel):
    side: str
    id: str | None = None
    name: str | None = None
    role: str | None = None
    device: str | None = None
    stable_id: str | None = None
    present: bool | None
    streaming: bool | None = None
    fps: float | None = None
    width: int | None = None
    height: int | None = None
    frame_count: int | None = None
    last_frame_at: datetime | None = None
    error: str | None = None
    source: TelemetrySource = TelemetrySource.UNAVAILABLE


class LeaderTelemetry(BaseModel):
    type: str
    present: bool | None
    streaming: bool | None = None
    rate_hz: float | None = None
    channels: int | None = None
    last_data_at: datetime | None = None
    error: str | None = None
    source: TelemetrySource = TelemetrySource.UNAVAILABLE


class MotorTelemetry(BaseModel):
    id: int
    joint: str
    detected: bool
    responding: bool
    enabled: bool | None = None
    position_rad: float | None = None
    velocity_rad_s: float | None = None
    acceleration_rad_s2: float | None = None
    torque_nm: float | None = None
    # Deprecated compatibility name for the controller target. New consumers
    # should use commanded_position_rad; position_rad remains measured feedback.
    control: float | None = None
    commanded_position_rad: float | None = None
    # commanded_position_rad - position_rad, only when both are valid.
    position_error_rad: float | None = None
    temperature_mos_c: float | None = None
    temperature_rotor_c: float | None = None
    fault: str | None = None
    last_feedback_at: datetime | None = None
    source: TelemetrySource = TelemetrySource.UNAVAILABLE


class GripperTelemetry(BaseModel):
    position_rad: float | None = None
    # 0.0 = fully closed, 1.0 = fully open. None = unknown.
    open_fraction: float | None = None


class RobotTelemetry(BaseModel):
    mode: Mode
    simulated: bool
    provider: str
    source: TelemetrySource
    captured_at: datetime
    measurement_state: MeasurementState = MeasurementState.UNAVAILABLE
    measurement_error: str | None = None
    last_measured_at: datetime | None = None
    stale_after_s: float = 1.0
    connection: ConnectionState
    operational: OperationalState
    calibration_state: CalibrationState
    motors: list[MotorTelemetry]
    can: CanTelemetry
    leader: LeaderTelemetry
    cameras: list[CameraTelemetry]
    gripper: GripperTelemetry | None = None
    ee_position: list[float] | None = None
    sim_time_s: float | None = None
    contacts: int | None = None


class RobotStateResponse(BaseModel):
    """Compact summary of the whole robot state."""

    mode: Mode
    simulated: bool
    provider: str
    source: TelemetrySource
    measurement_state: MeasurementState
    measurement_error: str | None = None
    last_measured_at: datetime | None = None
    connection: ConnectionState
    operational: OperationalState
    calibration_state: CalibrationState
    enabled: bool | None
    motors_responding: int
    motors_expected: int
    leader_streaming: bool | None
    cameras: dict[str, bool | None]
    can_up: bool | None
    updated_at: datetime | None


# -- simulation -------------------------------------------------------------

class SimEngineState(StrEnum):
    STOPPED = "stopped"
    INITIALIZING = "initializing"
    RUNNING = "running"
    PAUSED = "paused"
    FAULT = "fault"


class JointLimit(BaseModel):
    joint: str
    min: float
    max: float


class SimulationStatus(BaseModel):
    active: bool
    state: SimEngineState
    scene: str | None = None
    model: str | None = None
    arm: str | None = None
    sim_time_s: float | None = None
    physics_hz: float | None = None
    realtime_rate: float | None = None
    contacts: int | None = None
    targets: list[float] | None = None
    limits: list[JointLimit] = []
    actions: list[str] = []
    error: str | None = None
    # Always true: the sim never observes physical hardware.
    simulated: bool = True


class SimCommandAction(StrEnum):
    START = "start"
    PAUSE = "pause"
    RESUME = "resume"
    RESET = "reset"
    STOP = "stop"


class SimCommandRequest(BaseModel):
    action: SimCommandAction


class JointTargetsRequest(BaseModel):
    """Joint position targets in radians, J1..J8 (J8 = gripper)."""

    targets: list[float] = Field(min_length=8, max_length=8)

    @field_validator("targets")
    @classmethod
    def _finite(cls, values: list[float]) -> list[float]:
        import math

        if any(not math.isfinite(v) for v in values):
            raise ValueError("targets must be finite numbers")
        return values


class GripperRequest(BaseModel):
    # -0.785 = open, 0.0 = closed (OpenArm v2.0 right finger joint).
    position: float | None = None
    action: Literal["open", "close"] | None = None


class SimActionRequest(BaseModel):
    name: Literal["lift", "home"]


class SimCommandResponse(BaseModel):
    ok: bool
    message: str
    status: SimulationStatus


class RobotTelemetryMessage(BaseModel):
    type: Literal["robot_telemetry"] = "robot_telemetry"
    telemetry: RobotTelemetry
