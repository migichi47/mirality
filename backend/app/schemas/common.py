from datetime import datetime
from enum import StrEnum

from pydantic import BaseModel


class Mode(StrEnum):
    SIMULATION = "simulation"
    HARDWARE = "hardware"
    MUJOCO = "mujoco"


class ConnectionState(StrEnum):
    CONNECTED = "connected"
    PARTIAL = "partial"
    DISCONNECTED = "disconnected"
    CONNECTING = "connecting"
    UNKNOWN = "unknown"


class CheckStatus(StrEnum):
    PASS = "pass"
    FAIL = "fail"
    UNKNOWN = "unknown"
    SKIPPED = "skipped"
    PENDING = "pending"


class OperationalState(StrEnum):
    """What the robot is doing, separate from whether it is connected."""

    IDLE = "idle"
    INITIALIZING = "initializing"
    READY = "ready"
    OPERATING = "operating"
    PAUSED = "paused"
    FAULT = "fault"
    EMERGENCY_STOPPED = "emergency_stopped"
    UNKNOWN = "unknown"


class CalibrationState(StrEnum):
    CALIBRATED = "calibrated"
    UNCALIBRATED = "uncalibrated"
    CALIBRATING = "calibrating"
    CALIBRATION_REQUIRED = "calibration_required"
    UNKNOWN = "unknown"


class TelemetrySource(StrEnum):
    """Where a telemetry value came from. UNAVAILABLE = no value exists."""

    SIMULATED = "simulated"
    PHYSICAL = "physical"
    UNAVAILABLE = "unavailable"


class MeasurementState(StrEnum):
    """Freshness/availability of measured telemetry, independent of connection."""

    NOT_CHECKED = "not_checked"
    CONNECTING = "connecting"
    AVAILABLE = "available"
    STALE = "stale"
    UNAVAILABLE = "unavailable"
    ERROR = "error"


class HealthResponse(BaseModel):
    status: str
    service: str
    version: str
    mode: Mode
    simulated: bool
    uptime_s: float
    time: datetime


class ProcessInfo(BaseModel):
    name: str
    argv: list[str]
    state: str
    pid: int | None
    exit_code: int | None
    timed_out: bool
    started_at: datetime
    ended_at: datetime | None


class ProcessListResponse(BaseModel):
    processes: list[ProcessInfo]
