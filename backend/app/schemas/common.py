from datetime import datetime
from enum import StrEnum

from pydantic import BaseModel


class Mode(StrEnum):
    SIMULATION = "simulation"
    HARDWARE = "hardware"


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
