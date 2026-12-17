"""Camera inventory and live-capture API models."""

from datetime import datetime
from typing import Literal

from pydantic import BaseModel


CameraConnectionState = Literal["missing", "detected", "connecting", "streaming", "stale", "error", "unavailable"]


class CameraDevice(BaseModel):
    id: str
    name: str
    role: str
    device_path: str | None = None
    stable_id: str | None = None
    configured: bool
    required: bool = False
    present: bool
    state: CameraConnectionState
    streaming: bool = False
    fps: float | None = None
    width: int | None = None
    height: int | None = None
    frame_count: int = 0
    last_frame_at: datetime | None = None
    error: str | None = None
    preview_url: str | None = None


class CameraSnapshot(BaseModel):
    backend_available: bool
    backend_error: str | None = None
    updated_at: datetime
    cameras: list[CameraDevice]


class CameraSnapshotMessage(BaseModel):
    type: Literal["camera_snapshot"] = "camera_snapshot"
    snapshot: CameraSnapshot


class CameraStreamResponse(BaseModel):
    camera: CameraDevice
    streaming: bool
    message: str


class CameraPreview(BaseModel):
    camera_id: str
    mime_type: str
    data_url: str
    captured_at: datetime
    width: int | None = None
    height: int | None = None
    sequence: int
