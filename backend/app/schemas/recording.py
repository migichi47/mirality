"""LeRobot recording session and dataset API models."""

from datetime import datetime
from enum import StrEnum
from typing import Literal

from pydantic import BaseModel, Field, field_validator

from app.schemas.cameras import CameraDevice
from app.schemas.common import TelemetrySource
from app.schemas.hardware import CheckReport


class RecordingSessionState(StrEnum):
    CONFIGURED = "configured"
    VALIDATING = "validating"
    READY = "ready"
    RECORDING = "recording"
    STOPPING = "stopping"
    COMPLETED = "completed"
    FAILED = "failed"


class RecordingDevice(BaseModel):
    id: str
    label: str
    source: TelemetrySource
    provider: str
    available: bool
    message: str


class RecordingCreateRequest(BaseModel):
    name: str = Field(min_length=1, max_length=80)
    task: str = Field(default="openarm demonstration", min_length=1, max_length=300)
    device_id: str = Field(min_length=1, max_length=80)
    camera_ids: list[str] = Field(min_length=1, max_length=8)
    dataset_name: str = Field(min_length=1, max_length=80)
    fps: float | None = Field(default=None, ge=1, le=60)

    @field_validator("name", "dataset_name")
    @classmethod
    def _safe_name(cls, value: str) -> str:
        cleaned = value.strip()
        if not cleaned or any(char in cleaned for char in ('/', '\\', '..')):
            raise ValueError("names must be non-empty and cannot contain path traversal")
        return cleaned


class RecordingSession(BaseModel):
    id: str
    name: str
    task: str
    device_id: str
    device_label: str
    camera_ids: list[str]
    dataset_name: str
    dataset_path: str
    fps: float
    state: RecordingSessionState
    episode_index: int | None = None
    created_at: datetime
    validated_at: datetime | None = None
    started_at: datetime | None = None
    stopped_at: datetime | None = None
    duration_s: float = 0.0
    frames_written: int = 0
    camera_frames_written: dict[str, int] = {}
    fresh_camera_frames: dict[str, int] = {}
    reused_camera_frames: dict[str, int] = {}
    reused_robot_samples: int = 0
    warnings: list[str] = []
    error: str | None = None


class RecordingValidation(BaseModel):
    session_id: str
    ready: bool
    checked_at: datetime
    checks: list[CheckReport]
    warnings: list[str] = []


class RecordingDevicesResponse(BaseModel):
    robots: list[RecordingDevice]
    cameras: list[CameraDevice]
    recording_backend_available: bool
    recording_backend_error: str | None = None
    dataset_root: str
    default_fps: float


class RecordingRootStatus(BaseModel):
    root: str
    configured_root: str
    saved_root: str | None = None
    environment_root: str | None = None
    source: Literal["default", "saved", "environment", "session"]
    writable: bool
    free_bytes: int | None = None
    persisted: bool


class RecordingRootUpdateRequest(BaseModel):
    path: str = Field(min_length=1, max_length=500)
    persist: bool = True

    @field_validator("path")
    @classmethod
    def _safe_path(cls, value: str) -> str:
        cleaned = value.strip()
        if not cleaned or "\x00" in cleaned:
            raise ValueError("recording root must be a non-empty path")
        return cleaned


class RecordingDirectoryEntry(BaseModel):
    name: str
    path: str
    writable: bool = True


class RecordingDirectoryListing(BaseModel):
    path: str
    parent: str | None = None
    exists: bool
    writable: bool
    free_bytes: int | None = None
    entries: list[RecordingDirectoryEntry]
    shortcuts: list[RecordingDirectoryEntry]


class RecordingDirectoryCreateRequest(BaseModel):
    path: str = Field(min_length=1, max_length=500)
    name: str = Field(min_length=1, max_length=80)

    @field_validator("name")
    @classmethod
    def _safe_folder_name(cls, value: str) -> str:
        cleaned = value.strip()
        if not cleaned or cleaned in {".", ".."} or any(c in cleaned for c in ("/", "\\", "..", "\x00")):
            raise ValueError("folder name cannot be empty or contain path separators")
        return cleaned


class RecordingSessionsResponse(BaseModel):
    sessions: list[RecordingSession]


class DatasetHistoryEntry(BaseModel):
    dataset_name: str
    dataset_path: str
    codebase_version: str | None = None
    total_episodes: int
    total_frames: int
    total_videos: int
    fps: float | None = None
    last_recorded_at: datetime | None = None
    status: str


class RecordingHistoryResponse(BaseModel):
    datasets: list[DatasetHistoryEntry]
