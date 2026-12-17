"""Synchronized robot/camera episode recording.

One recording service owns active sessions. Camera captures remain owned by the
shared CameraService; this service subscribes to already-running captures and
never creates a second device reader.
"""

from __future__ import annotations

import asyncio
import json
import math
import os
import shutil
import time
import uuid
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

import numpy as np

from app.cameras.capture import CapturedFrame, opencv_available
from app.cameras.service import CameraError, CameraService
from app.core.config import Settings
from app.core.logging import get_logger
from app.schemas.common import CheckStatus, MeasurementState, TelemetrySource
from app.schemas.hardware import CheckReport
from app.schemas.recording import (
    DatasetHistoryEntry,
    RecordingCreateRequest,
    RecordingDevice,
    RecordingDirectoryEntry,
    RecordingDirectoryListing,
    RecordingRootStatus,
    RecordingSession,
    RecordingSessionState,
    RecordingValidation,
)
from app.services.hardware_manager import HardwareManager

log = get_logger("recording")

STATE_NAMES = tuple(f"joint_{index + 1}_position_rad" for index in range(8))
ACTION_NAMES = tuple(f"joint_{index + 1}_commanded_rad" for index in range(8))


def _now() -> datetime:
    return datetime.now(timezone.utc)


def _check(
    check_id: str,
    label: str,
    status: CheckStatus,
    message: str,
    *,
    error: str | None = None,
    details: dict | None = None,
) -> CheckReport:
    return CheckReport(
        id=check_id,
        label=label,
        status=status,
        message=message,
        error=error,
        checked_at=_now(),
        simulated=False,
        details=details or {},
    )


def pyarrow_available() -> tuple[bool, str | None]:
    try:
        import pyarrow  # noqa: F401
        import pyarrow.parquet  # noqa: F401
    except Exception as exc:
        return False, f"pyarrow is not installed: {exc}"
    return True, None


class RecordingService:
    def __init__(self, manager: HardwareManager) -> None:
        self.manager = manager
        self.settings: Settings = manager.settings
        self._configured_root = self._resolve_root(self.settings.recording_root, allow_relative=True)
        self.root = self._configured_root
        self._root_source = self.settings.recording_root_source
        self._environment_root = (
            self._configured_root if self._root_source == "environment" else None
        )
        self._saved_root = self._configured_root if self._root_source == "saved" else None
        self._config_path = Path(self.settings.recording_config_path).expanduser() \
            if self.settings.recording_config_path else None
        self._sessions: dict[str, RecordingSession] = {}
        self._tasks: dict[str, asyncio.Task] = {}
        self._lock = asyncio.Lock()

    def backend_status(self) -> tuple[bool, str | None]:
        cv_ok, cv_error = opencv_available()
        pa_ok, pa_error = pyarrow_available()
        errors = [error for error in (cv_error, pa_error) if error]
        if cv_ok and pa_ok:
            return True, None
        return False, "; ".join(errors) or "recording backend unavailable"

    @staticmethod
    def _resolve_root(value: str, *, allow_relative: bool) -> Path:
        path = Path(value.strip()).expanduser()
        if not path.is_absolute():
            if not allow_relative:
                raise ValueError("recording root must be an absolute Linux/WSL path")
            path = Path.cwd() / path
        return path.resolve()

    @staticmethod
    def _storage_status(path: Path) -> tuple[bool, int | None]:
        probe = path if path.exists() else path.parent
        while not probe.exists() and probe != probe.parent:
            probe = probe.parent
        try:
            free = shutil.disk_usage(probe).free
        except OSError:
            free = None
        writable = probe.exists() and probe.is_dir() and os.access(probe, os.W_OK)
        return writable, free

    def _prepare_root(self, path: Path) -> int:
        if path.exists() and not path.is_dir():
            raise ValueError(f"recording root exists but is not a directory: {path}")
        try:
            path.mkdir(parents=True, exist_ok=True)
            probe = path / ".mirality-write-test"
            probe.write_text("ok", encoding="utf-8")
            probe.unlink()
            free = shutil.disk_usage(path).free
        except OSError as exc:
            raise ValueError(f"recording root is not writable: {exc}") from exc
        if free < self.settings.recording_min_free_bytes:
            raise ValueError(
                f"recording root has {free} bytes free; "
                f"{self.settings.recording_min_free_bytes} required"
            )
        return free

    def _write_saved_root(self, path: Path) -> None:
        if self._config_path is None:
            raise ValueError("recording preferences path is not configured")
        try:
            self._config_path.parent.mkdir(parents=True, exist_ok=True)
            temporary = self._config_path.with_suffix(".tmp")
            temporary.write_text(
                json.dumps({"recording_root": str(path)}, indent=2) + "\n",
                encoding="utf-8",
            )
            temporary.replace(self._config_path)
        except OSError as exc:
            raise ValueError(f"could not save recording preference: {exc}") from exc

    def root_status(self) -> RecordingRootStatus:
        writable, free = self._storage_status(self.root)
        return RecordingRootStatus(
            root=str(self.root),
            configured_root=str(self._configured_root),
            saved_root=str(self._saved_root) if self._saved_root else None,
            environment_root=str(self._environment_root) if self._environment_root else None,
            source=self._root_source,
            writable=writable,
            free_bytes=free,
            persisted=self._saved_root == self.root,
        )

    async def set_root(self, path: str, *, persist: bool = True) -> RecordingRootStatus:
        candidate = self._resolve_root(path, allow_relative=False)
        async with self._lock:
            active = [
                session for session in self._sessions.values()
                if session.state in (RecordingSessionState.RECORDING, RecordingSessionState.STOPPING)
            ]
            if active:
                raise RuntimeError(f"stop recording session {active[0].id!r} before changing the save location")
            self._prepare_root(candidate)
            if persist:
                self._write_saved_root(candidate)
                self._saved_root = candidate
            self.root = candidate
            if candidate == self._environment_root:
                self._root_source = "environment"
            elif persist:
                self._root_source = "saved"
            else:
                self._root_source = "session"
            for session in self._sessions.values():
                if session.started_at is None:
                    session.dataset_path = str(self.root / session.dataset_name)
            return self.root_status()

    def _browse_shortcuts(self) -> list[RecordingDirectoryEntry]:
        entries: list[RecordingDirectoryEntry] = []
        seen: set[str] = set()

        def add(label: str, path: Path, *, must_exist: bool = True) -> None:
            resolved = str(path)
            if resolved not in seen and (path.is_dir() or not must_exist):
                seen.add(resolved)
                entries.append(RecordingDirectoryEntry(
                    name=label, path=resolved, writable=os.access(path, os.W_OK),
                ))

        add("Home", Path.home())
        add("Current save location", self.root, must_exist=False)
        windows_drive = Path("/mnt/c")
        users = windows_drive / "Users"
        if users.is_dir():
            for desktop in sorted(users.glob("*/Desktop"))[:4]:
                add(f"Desktop ({desktop.parent.name})", desktop)
        add("Windows C:", windows_drive)
        add("Temporary (/tmp)", Path("/tmp"))
        return entries

    def browse(self, raw_path: str | None = None) -> RecordingDirectoryListing:
        if raw_path is None or not raw_path.strip():
            path = self.root
        else:
            path = Path(raw_path.strip()).expanduser()
            if not path.is_absolute():
                raise ValueError("browse path must be an absolute Linux/WSL path")
            path = path.resolve()
        exists = path.is_dir()
        writable, free = self._storage_status(path)
        entries: list[RecordingDirectoryEntry] = []
        if exists:
            try:
                children = sorted(
                    (child for child in path.iterdir() if child.is_dir() and not child.name.startswith(".")),
                    key=lambda child: child.name.lower(),
                )
            except OSError as exc:
                raise ValueError(f"could not list {path}: {exc}") from exc
            entries = [
                RecordingDirectoryEntry(
                    name=child.name, path=str(child), writable=os.access(child, os.W_OK),
                )
                for child in children[:200]
            ]
        return RecordingDirectoryListing(
            path=str(path),
            parent=str(path.parent) if path != path.parent else None,
            exists=exists,
            writable=writable,
            free_bytes=free,
            entries=entries,
            shortcuts=self._browse_shortcuts(),
        )

    def create_directory(self, raw_path: str, name: str) -> RecordingDirectoryListing:
        parent = Path(raw_path.strip()).expanduser()
        if not parent.is_absolute():
            raise ValueError("parent path must be an absolute Linux/WSL path")
        target = parent / name
        try:
            target.mkdir(parents=False, exist_ok=True)
        except OSError as exc:
            raise ValueError(f"could not create folder: {exc}") from exc
        return self.browse(str(target))

    async def devices(self) -> tuple[list[RecordingDevice], list]:
        cameras = (await self.manager.cameras.refresh_if_due()).cameras
        telemetry = self.manager.telemetry.latest
        simulated = self.manager.provider.simulated
        available = telemetry is not None and telemetry.measurement_state is not MeasurementState.ERROR
        robots = [
            RecordingDevice(
                id="openarm_mujoco" if simulated else "openarm_follower",
                label="OpenArm MuJoCo" if simulated else "OpenArm Follower",
                source=TelemetrySource.SIMULATED if simulated else TelemetrySource.PHYSICAL,
                provider=self.manager.provider.name,
                available=available,
                message=(
                    "robot telemetry is available"
                    if available
                    else "robot telemetry is not currently available"
                ),
            )
        ]
        return robots, cameras

    async def create(self, request: RecordingCreateRequest) -> RecordingSession:
        robots, cameras = await self.devices()
        robot = next((item for item in robots if item.id == request.device_id), None)
        if robot is None:
            raise ValueError(f"recording device {request.device_id!r} was not discovered")
        known = {camera.id for camera in cameras}
        unknown = [camera_id for camera_id in request.camera_ids if camera_id not in known]
        if unknown:
            raise ValueError("unknown camera id(s): " + ", ".join(unknown))
        session = RecordingSession(
            id=uuid.uuid4().hex[:12],
            name=request.name,
            task=request.task,
            device_id=request.device_id,
            device_label=robot.label,
            camera_ids=list(dict.fromkeys(request.camera_ids)),
            dataset_name=request.dataset_name,
            dataset_path=str(self.root / request.dataset_name),
            fps=float(request.fps or self.settings.recording_fps),
            state=RecordingSessionState.CONFIGURED,
            created_at=_now(),
        )
        self._sessions[session.id] = session
        return session

    def session(self, session_id: str) -> RecordingSession:
        try:
            return self._sessions[session_id]
        except KeyError as exc:
            raise KeyError(f"recording session {session_id!r} does not exist") from exc

    def sessions(self) -> list[RecordingSession]:
        return sorted(self._sessions.values(), key=lambda item: item.created_at, reverse=True)

    async def validate(self, session_id: str) -> RecordingValidation:
        session = self.session(session_id)
        session.state = RecordingSessionState.VALIDATING
        checks: list[CheckReport] = []
        warnings: list[str] = []

        backend_ready, backend_error = self.backend_status()
        checks.append(_check(
            "recording_backend", "Recording backend",
            CheckStatus.PASS if backend_ready else CheckStatus.FAIL,
            "OpenCV video and Parquet writers are available" if backend_ready else "Recording backend unavailable",
            error=backend_error,
        ))

        try:
            self.root.mkdir(parents=True, exist_ok=True)
            probe = self.root / ".mirality-write-test"
            probe.write_text("ok")
            probe.unlink()
            writable = True
            storage_error = None
        except OSError as exc:
            writable = False
            storage_error = str(exc)
        free = shutil.disk_usage(self.root if self.root.exists() else self.root.parent).free
        storage_ok = writable and free >= self.settings.recording_min_free_bytes
        checks.append(_check(
            "storage", "Dataset storage",
            CheckStatus.PASS if storage_ok else CheckStatus.FAIL,
            f"{free / (1024 ** 3):.2f} GiB free" if writable else "dataset root is not writable",
            error=storage_error or (
                f"less than {self.settings.recording_min_free_bytes} bytes free" if writable else None
            ),
            details={"path": str(self.root / session.dataset_name), "free_bytes": free},
        ))

        telemetry = self.manager.telemetry.latest
        telemetry_ok = telemetry is not None and telemetry.measurement_state in (
            MeasurementState.AVAILABLE, MeasurementState.STALE,
        )
        checks.append(_check(
            "robot_state", "Robot state source",
            CheckStatus.PASS if telemetry_ok else CheckStatus.FAIL,
            (
                f"{self.manager.provider.name} telemetry is {telemetry.measurement_state.value}"
                if telemetry else "no robot telemetry has been captured"
            ),
            error=telemetry.measurement_error if telemetry else "robot telemetry unavailable",
        ))
        if telemetry and telemetry.measurement_state is MeasurementState.STALE:
            warnings.append("robot telemetry is stale; stale samples will be recorded with their real timestamps")
        if telemetry:
            measured = sum(1 for motor in telemetry.motors if motor.position_rad is not None)
            if measured < len(telemetry.motors):
                warnings.append(f"only {measured}/{len(telemetry.motors)} joint positions are currently available")

        for camera_id in session.camera_ids:
            try:
                device = await self.manager.cameras.start_stream(camera_id)
                await self.manager.cameras.wait_for_frame(camera_id, timeout_s=3.0)
                latest = self.manager.cameras.get(camera_id)
                checks.append(_check(
                    f"camera_{camera_id}", f"Camera {device.name}",
                    CheckStatus.PASS,
                    f"{latest.width or '?'}x{latest.height or '?'} stream verified",
                    details={"fps": latest.fps, "device_path": latest.device_path},
                ))
            except (CameraError, TimeoutError, Exception) as exc:
                try:
                    error = self.manager.cameras.get(camera_id).error or str(exc)
                except CameraError:
                    error = str(exc)
                checks.append(_check(
                    f"camera_{camera_id}", f"Camera {camera_id}",
                    CheckStatus.FAIL,
                    "camera stream could not be verified",
                    error=error,
                ))

        ready = all(check.status is CheckStatus.PASS for check in checks)
        session.validated_at = _now()
        session.warnings = warnings
        session.state = RecordingSessionState.READY if ready else RecordingSessionState.FAILED
        session.error = None if ready else "recording prerequisites failed"
        return RecordingValidation(
            session_id=session.id,
            ready=ready,
            checked_at=session.validated_at,
            checks=checks,
            warnings=warnings,
        )

    async def start(self, session_id: str) -> RecordingSession:
        async with self._lock:
            session = self.session(session_id)
            if session.state is RecordingSessionState.RECORDING:
                return session
            active = [
                item for item in self._sessions.values()
                if item.state in (RecordingSessionState.RECORDING, RecordingSessionState.STOPPING)
            ]
            if active:
                raise RuntimeError(f"recording session {active[0].id!r} is already active")
            validation = await self.validate(session_id)
            if not validation.ready:
                raise RuntimeError("recording prerequisites failed: " + "; ".join(
                    check.message + (f" ({check.error})" if check.error else "")
                    for check in validation.checks if check.status is CheckStatus.FAIL
                ))
            session.state = RecordingSessionState.RECORDING
            session.started_at = _now()
            session.error = None
            task = asyncio.create_task(self._record(session), name=f"recording-{session.id}")
            self._tasks[session.id] = task
            task.add_done_callback(lambda done: self._task_done(session.id, done))
            return session

    async def stop(self, session_id: str) -> RecordingSession:
        session = self.session(session_id)
        if session.state not in (RecordingSessionState.RECORDING, RecordingSessionState.READY):
            return session
        session.state = RecordingSessionState.STOPPING
        task = self._tasks.get(session_id)
        if task is not None:
            task.cancel()
            await asyncio.gather(task, return_exceptions=True)
        if session.state is RecordingSessionState.STOPPING:
            session.state = RecordingSessionState.COMPLETED
            session.stopped_at = _now()
            session.duration_s = (session.stopped_at - session.started_at).total_seconds() if session.started_at else 0.0
        return session

    def _task_done(self, session_id: str, task: asyncio.Task) -> None:
        self._tasks.pop(session_id, None)
        session = self._sessions.get(session_id)
        if session is None:
            return
        if task.cancelled():
            if session.state is RecordingSessionState.STOPPING:
                session.state = RecordingSessionState.COMPLETED
                session.stopped_at = _now()
            return
        exc = task.exception()
        if exc is not None:
            session.state = RecordingSessionState.FAILED
            session.error = f"{type(exc).__name__}: {exc}"
            session.stopped_at = _now()
            log.error("recording failed", extra={"session": session_id, "error": session.error})
        elif session.state is RecordingSessionState.RECORDING:
            session.state = RecordingSessionState.COMPLETED
            session.stopped_at = _now()
        if session.started_at and session.stopped_at:
            session.duration_s = max(0.0, (session.stopped_at - session.started_at).total_seconds())

    async def _record(self, session: RecordingSession) -> None:
        dataset = Path(session.dataset_path)
        episode_index = self._next_episode_index(dataset)
        session.episode_index = episode_index
        data_dir = dataset / "data" / "chunk-000"
        video_dir = dataset / "videos" / "chunk-000"
        meta_dir = dataset / "meta"
        for path in (data_dir, video_dir, meta_dir):
            path.mkdir(parents=True, exist_ok=True)

        rows: list[dict[str, Any]] = []
        writers: dict[str, Any] = {}
        latest_images: dict[str, Any] = {}
        latest_frames: dict[str, CapturedFrame] = {}
        camera_counts = {camera_id: 0 for camera_id in session.camera_ids}
        camera_reused = {camera_id: 0 for camera_id in session.camera_ids}
        last_camera_at = {camera_id: None for camera_id in session.camera_ids}
        last_robot_at = None
        reused_robot = 0
        codec = "mp4v"
        start_monotonic = time.monotonic()
        interval = 1.0 / session.fps
        prior_frames = self._existing_total_frames(dataset)

        try:
            for camera_id in session.camera_ids:
                await self.manager.cameras.start_stream(camera_id)
                frame = self.manager.cameras.latest_frame(camera_id)
                if frame is None:
                    frame = await self.manager.cameras.wait_for_frame(camera_id, timeout_s=3.0)
                image = self._image(frame)
                if image is None:
                    raise RuntimeError(f"camera {camera_id!r} produced a frame that could not be decoded")
                latest_images[camera_id] = image
                latest_frames[camera_id] = frame
                last_camera_at[camera_id] = frame.captured_at
                camera_counts[camera_id] = 1

            while True:
                tick = time.monotonic() - start_monotonic
                telemetry = self.manager.telemetry.latest
                if telemetry is None:
                    raise RuntimeError("robot telemetry disappeared during recording")

                for camera_id in session.camera_ids:
                    frame = self.manager.cameras.latest_frame(camera_id)
                    if frame is not None and frame.captured_at > last_camera_at[camera_id]:
                        image = self._image(frame)
                        if image is not None:
                            latest_images[camera_id] = image
                            latest_frames[camera_id] = frame
                            last_camera_at[camera_id] = frame.captured_at
                            camera_counts[camera_id] += 1
                        else:
                            camera_reused[camera_id] += 1
                    else:
                        camera_reused[camera_id] += 1

                    image = latest_images[camera_id]
                    writer = writers.get(camera_id)
                    if writer is None:
                        writer, codec = self._video_writer(
                            video_dir / self._video_key(camera_id) / f"episode_{episode_index:06d}.mp4",
                            latest_frames[camera_id], session.fps,
                        )
                        writers[camera_id] = writer
                    writer.write(image)

                state, action = self._vectors(telemetry)
                if last_robot_at is not None and telemetry.captured_at <= last_robot_at:
                    reused_robot += 1
                last_robot_at = telemetry.captured_at
                frame_index = len(rows)
                rows.append({
                    "observation.state": state.astype(np.float32),
                    "action": action.astype(np.float32),
                    "timestamp": np.float32(tick),
                    "frame_index": np.int64(frame_index),
                    "episode_index": np.int64(episode_index),
                    "index": np.int64(prior_frames + frame_index),
                    "task_index": np.int64(0),
                })
                session.frames_written = len(rows)
                session.camera_frames_written = dict.fromkeys(session.camera_ids, len(rows))
                session.fresh_camera_frames = dict(camera_counts)
                session.reused_camera_frames = dict(camera_reused)
                session.reused_robot_samples = reused_robot
                await asyncio.sleep(interval)
        except asyncio.CancelledError:
            if not rows:
                raise
        finally:
            for writer in writers.values():
                writer.release()
            if rows:
                self._write_episode(dataset, episode_index, session, rows, latest_frames)
        session.stopped_at = _now()

    def _video_writer(self, path: Path, frame: CapturedFrame, fps: float):
        try:
            import cv2
        except Exception as exc:
            raise RuntimeError(f"OpenCV is unavailable: {exc}") from exc
        path.parent.mkdir(parents=True, exist_ok=True)
        image = self._image(frame)
        if image is None:
            raise RuntimeError("camera frame could not be converted for video writing")
        size = (int(image.shape[1]), int(image.shape[0]))
        for codec in ("avc1", "mp4v"):
            writer = cv2.VideoWriter(str(path), cv2.VideoWriter_fourcc(*codec), fps, size)
            if writer.isOpened():
                return writer, codec
            writer.release()
        raise RuntimeError(f"OpenCV could not open a video writer for {path}")

    @staticmethod
    def _image(frame: CapturedFrame):
        if isinstance(frame.image, np.ndarray):
            return frame.image
        if isinstance(frame.image, (bytes, bytearray)):
            try:
                import cv2
            except Exception:
                return None
            encoded = np.frombuffer(frame.image, dtype=np.uint8)
            return cv2.imdecode(encoded, cv2.IMREAD_COLOR)
        return None

    @staticmethod
    def _vectors(telemetry) -> tuple[np.ndarray, np.ndarray]:
        positions = np.array([
            motor.position_rad if motor.position_rad is not None and math.isfinite(motor.position_rad) else np.nan
            for motor in telemetry.motors[:8]
        ], dtype=np.float32)
        if len(positions) < 8:
            positions = np.pad(positions, (0, 8 - len(positions)), constant_values=np.nan)
        actions = np.array([
            motor.commanded_position_rad
            if motor.commanded_position_rad is not None and math.isfinite(motor.commanded_position_rad) else np.nan
            for motor in telemetry.motors[:8]
        ], dtype=np.float32)
        if len(actions) < 8:
            actions = np.pad(actions, (0, 8 - len(actions)), constant_values=np.nan)
        return positions, actions

    @staticmethod
    def _video_key(camera_id: str) -> str:
        return f"observation.images.{camera_id.removeprefix('camera_')}"

    @staticmethod
    def _next_episode_index(dataset: Path) -> int:
        info = dataset / "meta" / "info.json"
        if info.exists():
            try:
                return int(json.loads(info.read_text()).get("total_episodes", 0))
            except (OSError, ValueError, TypeError):
                pass
        existing = list((dataset / "data" / "chunk-000").glob("episode_*.parquet"))
        return len(existing)

    @staticmethod
    def _existing_total_frames(dataset: Path) -> int:
        info = dataset / "meta" / "info.json"
        try:
            return int(json.loads(info.read_text()).get("total_frames", 0)) if info.exists() else 0
        except (OSError, ValueError, TypeError):
            return 0

    def _write_episode(
        self,
        dataset: Path,
        episode_index: int,
        session: RecordingSession,
        rows: list[dict],
        latest_frames: dict[str, CapturedFrame],
    ) -> None:
        try:
            import pyarrow as pa
            import pyarrow.parquet as pq
        except Exception as exc:
            raise RuntimeError(f"pyarrow is unavailable: {exc}") from exc

        episode_path = dataset / "data" / "chunk-000" / f"episode_{episode_index:06d}.parquet"
        table = pa.Table.from_pylist(rows)
        pq.write_table(table, episode_path)

        tasks_path = dataset / "meta" / "tasks.jsonl"
        task_index = self._task_index(tasks_path, session.task)
        if task_index != 0:
            # Rows were sampled before the deduplicated task index was known.
            for row in rows:
                row["task_index"] = np.int64(task_index)
            table = pa.Table.from_pylist(rows)
            pq.write_table(table, episode_path)

        episodes_path = dataset / "meta" / "episodes.jsonl"
        with episodes_path.open("a", encoding="utf-8") as handle:
            handle.write(json.dumps({
                "episode_index": episode_index,
                "tasks": [session.task],
                "length": len(rows),
            }) + "\n")

        stats_path = dataset / "meta" / "episodes_stats.jsonl"
        with stats_path.open("a", encoding="utf-8") as handle:
            handle.write(json.dumps({
                "episode_index": episode_index,
                "stats": self._stats(rows),
            }) + "\n")

        info_path = dataset / "meta" / "info.json"
        prior = json.loads(info_path.read_text()) if info_path.exists() else {}
        total_episodes = int(prior.get("total_episodes", 0)) + 1
        total_frames = int(prior.get("total_frames", 0)) + len(rows)
        total_videos = int(prior.get("total_videos", 0)) + len(session.camera_ids)
        video_keys = [self._video_key(camera_id) for camera_id in session.camera_ids]
        features = dict(prior.get("features") or {})
        features.update({
            "observation.state": {
                "dtype": "float32", "shape": [8], "names": list(STATE_NAMES),
            },
            "action": {
                "dtype": "float32", "shape": [8], "names": list(ACTION_NAMES),
            },
            "timestamp": {"dtype": "float32", "shape": [1]},
            "frame_index": {"dtype": "int64", "shape": [1]},
            "episode_index": {"dtype": "int64", "shape": [1]},
            "index": {"dtype": "int64", "shape": [1]},
            "task_index": {"dtype": "int64", "shape": [1]},
        })
        for camera_id, key in zip(session.camera_ids, video_keys, strict=True):
            frame = latest_frames[camera_id]
            features[key] = {
                "dtype": "video",
                "shape": [frame.height, frame.width, 3],
                "names": ["height", "width", "channels"],
            }
        info = {
            "codebase_version": "v2.1",
            "robot_type": self.manager.settings.robot,
            "total_episodes": total_episodes,
            "total_frames": total_frames,
            "total_tasks": len(self._read_jsonl(tasks_path)),
            "total_videos": total_videos,
            "total_chunks": 1,
            "chunks_size": 1000,
            "fps": session.fps,
            "splits": {"train": f"0:{total_episodes}"},
            "data_path": "data/chunk-{episode_chunk:03d}/episode_{episode_index:06d}.parquet",
            "video_path": "videos/chunk-{episode_chunk:03d}/{video_key}/episode_{episode_index:06d}.mp4",
            "features": features,
        }
        info_path.write_text(json.dumps(info, indent=2) + "\n")

    @staticmethod
    def _read_jsonl(path: Path) -> list[dict]:
        if not path.exists():
            return []
        return [json.loads(line) for line in path.read_text().splitlines() if line.strip()]

    def _task_index(self, tasks_path: Path, task: str) -> int:
        tasks = self._read_jsonl(tasks_path)
        for item in tasks:
            if item.get("task") == task:
                return int(item["task_index"])
        index = len(tasks)
        with tasks_path.open("a", encoding="utf-8") as handle:
            handle.write(json.dumps({"task_index": index, "task": task}) + "\n")
        return index

    @staticmethod
    def _stats(rows: list[dict]) -> dict:
        result = {}
        for key in ("observation.state", "action"):
            values = np.stack([row[key] for row in rows])
            columns = []
            for index in range(values.shape[1]):
                finite = values[np.isfinite(values[:, index]), index]
                columns.append((
                    float(finite.min()) if finite.size else None,
                    float(finite.max()) if finite.size else None,
                    float(finite.mean()) if finite.size else None,
                    float(finite.std()) if finite.size else None,
                    int(finite.size),
                ))
            result[key] = {
                "min": [column[0] for column in columns],
                "max": [column[1] for column in columns],
                "mean": [column[2] for column in columns],
                "std": [column[3] for column in columns],
                "count": [column[4] for column in columns],
            }
        timestamps = np.array([row["timestamp"] for row in rows], dtype=np.float64)
        result["timestamp"] = {
            "min": [float(timestamps.min())],
            "max": [float(timestamps.max())],
            "mean": [float(timestamps.mean())],
            "std": [float(timestamps.std())],
            "count": [len(rows)],
        }
        return result

    def history(self) -> list[DatasetHistoryEntry]:
        entries = []
        if not self.root.exists():
            return entries
        for info_path in self.root.glob("*/meta/info.json"):
            try:
                info = json.loads(info_path.read_text())
                episodes = self._read_jsonl(info_path.parent / "episodes.jsonl")
                entries.append(DatasetHistoryEntry(
                    dataset_name=info_path.parents[1].name,
                    dataset_path=str(info_path.parents[1]),
                    codebase_version=info.get("codebase_version"),
                    total_episodes=int(info.get("total_episodes", len(episodes))),
                    total_frames=int(info.get("total_frames", sum(item.get("length", 0) for item in episodes))),
                    total_videos=int(info.get("total_videos", 0)),
                    fps=info.get("fps"),
                    last_recorded_at=datetime.fromtimestamp(info_path.stat().st_mtime, timezone.utc),
                    status="complete",
                ))
            except (OSError, ValueError, TypeError) as exc:
                entries.append(DatasetHistoryEntry(
                    dataset_name=info_path.parents[1].name,
                    dataset_path=str(info_path.parents[1]),
                    total_episodes=0,
                    total_frames=0,
                    total_videos=0,
                    status=f"invalid: {exc}",
                ))
        return sorted(entries, key=lambda item: item.last_recorded_at or datetime.min.replace(tzinfo=timezone.utc), reverse=True)

    async def aclose(self) -> None:
        for task in list(self._tasks.values()):
            task.cancel()
        if self._tasks:
            await asyncio.gather(*self._tasks.values(), return_exceptions=True)
