"""LeRobot recording session and dataset API models."""

from datetime import datetime
from enum import StrEnum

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
    """The fixed local dataset root — recordings always live here."""

    root: str
    writable: bool
    free_bytes: int | None = None


class RecordingLibraryVideo(BaseModel):
    key: str
    camera: str
    url: str
    size_bytes: int


class RecordingLibraryEpisode(BaseModel):
    index: int
    name: str
    length: int | None = None
    tasks: list[str] = []
    videos: list[RecordingLibraryVideo] = []


class RecordingLibraryDataset(BaseModel):
    name: str
    path: str
    codebase_version: str | None = None
    total_frames: int = 0
    fps: float | None = None
    tasks: list[str] = []
    size_bytes: int = 0
    modified_at: datetime | None = None
    episodes: list[RecordingLibraryEpisode] = []


class RecordingLibraryResponse(BaseModel):
    root: str
    datasets: list[RecordingLibraryDataset]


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
