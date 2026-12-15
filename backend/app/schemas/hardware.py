from datetime import datetime
from typing import Any, Literal

from pydantic import BaseModel

from app.schemas.common import (
    CalibrationState,
    CheckStatus,
    ConnectionState,
    Mode,
    OperationalState,
    TelemetrySource,
)


class MotorSummary(BaseModel):
    expected: int
    detected: int
    responding_count: int
    # None = communication has not been verified (never True by default).
    responding: bool | None
    missing_ids: list[int]


class RobotStatus(BaseModel):
    name: str
    type: str
    connection: ConnectionState
    can_interface: str
    motors: MotorSummary
    # Operational readiness is separate from connection. None = not determinable.
    calibrated: bool | None
    enabled: bool | None
    operational: OperationalState = OperationalState.UNKNOWN
    calibration_state: CalibrationState = CalibrationState.UNKNOWN


class LeaderStatus(BaseModel):
    type: str
    connected: bool | None
    streaming: bool | None


class CameraStatus(BaseModel):
    right: bool | None
    left: bool | None


class HardwareStatus(BaseModel):
    mode: Mode
    # True when every value below comes from the mock provider, not from physical hardware.
    simulated: bool
    provider: str
    robot: RobotStatus
    leader: LeaderStatus
    cameras: CameraStatus
    cycle: int
    updated_at: datetime | None


class CheckReport(BaseModel):
    id: str
    label: str
    status: CheckStatus
    message: str
    error: str | None = None
    hint: str | None = None
    simulated: bool
    checked_at: datetime | None = None
    last_success_at: datetime | None = None
    duration_ms: float | None = None
    details: dict[str, Any] = {}


class MotorState(BaseModel):
    id: int
    joint: str
    detected: bool
    responding: bool
    # None = the provider could not verify the torque state.
    enabled: bool | None = None
    position_rad: float | None = None
    velocity_rad_s: float | None = None
    acceleration_rad_s2: float | None = None
    torque_nm: float | None = None
    control: float | None = None
    temperature_mos_c: float | None = None
    temperature_rotor_c: float | None = None
    fault: str | None = None
    last_feedback_at: datetime | None = None
    source: TelemetrySource = TelemetrySource.UNAVAILABLE


class HardwareDiagnostics(BaseModel):
    mode: Mode
    simulated: bool
    provider: str
    robot_connection: ConnectionState
    checks: list[CheckReport]
    motors: list[MotorState]
    tools: dict[str, bool]
    cycle: int
    updated_at: datetime | None


class HardwareConfig(BaseModel):
    mode: Mode
    simulated: bool
    provider: str
    robot_name: str
    robot_type: str
    leader_type: str
    can_interface: str
    expected_motor_ids: list[int]
    check_interval_s: float
    probe_interval_s: float
    active_probes: bool
    camera_devices: dict[str, str]
    sim_scenario: str | None
    telemetry_hz: float = 10.0


class HardwareSnapshotMessage(BaseModel):
    type: Literal["hardware_snapshot"] = "hardware_snapshot"
    status: HardwareStatus
    diagnostics: HardwareDiagnostics
