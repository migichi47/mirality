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
import subprocess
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
    RecordingLibraryDataset,
    RecordingLibraryEpisode,
    RecordingLibraryResponse,
    RecordingLibraryVideo,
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


def _ffmpeg_binary() -> str | None:
    try:
        import imageio_ffmpeg

        return imageio_ffmpeg.get_ffmpeg_exe()
    except Exception:
        return shutil.which("ffmpeg")


_H264_TAGS = ("avc1", "avc3", "h264", "H264", "x264", "hev1", "hvc1")


def _is_h264(path: Path) -> bool:
    try:
        import cv2

        capture = cv2.VideoCapture(str(path))
        if not capture.isOpened():
            return False
        fourcc = int(capture.get(cv2.CAP_PROP_FOURCC))
        capture.release()
        return fourcc in {cv2.VideoWriter_fourcc(*tag) for tag in _H264_TAGS}
    except Exception:
        return False


class _FfmpegVideoWriter:
    """Pipe raw BGR frames into an ffmpeg subprocess producing H.264 MP4.

    OpenCV's VideoWriter in this environment can only emit mp4v, which browsers
    and most LeRobot tooling cannot decode. imageio-ffmpeg ships a static
    ffmpeg with libx264, so we feed it frames over stdin instead.
    """

    def __init__(self, ffmpeg: str, path: Path, size: tuple[int, int], fps: float) -> None:
        self._path = path
        self._proc = subprocess.Popen(
            [
                ffmpeg, "-loglevel", "error", "-y",
                "-f", "rawvideo", "-pix_fmt", "bgr24",
                "-s", f"{size[0]}x{size[1]}", "-r", f"{fps:g}", "-i", "-",
                "-an", "-c:v", "libx264", "-preset", "veryfast",
                "-pix_fmt", "yuv420p", "-movflags", "+faststart",
                str(path),
            ],
            stdin=subprocess.PIPE,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
        )

    def write(self, image: np.ndarray) -> None:
        try:
            self._proc.stdin.write(image.tobytes())
        except (BrokenPipeError, OSError) as exc:
            raise RuntimeError(f"ffmpeg video writer failed for {self._path}") from exc

    def release(self) -> None:
        if self._proc.stdin and not self._proc.stdin.closed:
            try:
                self._proc.stdin.close()
            except OSError:
                pass
        try:
            returncode = self._proc.wait(timeout=30)
        except subprocess.TimeoutExpired:
            self._proc.kill()
            returncode = self._proc.wait()
        if returncode != 0:
            log.error("ffmpeg video write failed", extra={
                "path": str(self._path), "returncode": returncode,
            })
            self._path.unlink(missing_ok=True)


class RecordingService:
    def __init__(self, manager: HardwareManager) -> None:
        self.manager = manager
        self.settings: Settings = manager.settings
        self.root = self._resolve_root(self.settings.recording_root, allow_relative=True)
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

    def root_status(self) -> RecordingRootStatus:
        writable, free = self._storage_status(self.root)
        return RecordingRootStatus(
            root=str(self.root),
            writable=writable,
            free_bytes=free,
        )

    def library(self) -> RecordingLibraryResponse:
        """Scan the fixed recording root for datasets, episodes and videos."""
        datasets = []
        if self.root.is_dir():
            for dataset_dir in sorted(
                (path for path in self.root.iterdir() if path.is_dir()),
                key=lambda path: path.stat().st_mtime,
                reverse=True,
            ):
                datasets.append(self._scan_dataset(dataset_dir))
        return RecordingLibraryResponse(root=str(self.root), datasets=datasets)

    def _scan_dataset(self, dataset_dir: Path) -> RecordingLibraryDataset:
        info: dict = {}
        try:
            info = json.loads((dataset_dir / "meta" / "info.json").read_text())
        except (OSError, ValueError):
            pass
        episode_meta = {
            int(item["episode_index"]): item
            for item in self._read_jsonl(dataset_dir / "meta" / "episodes.jsonl")
            if isinstance(item.get("episode_index"), int)
        }
        tasks = [
            str(item["task"]) for item in self._read_jsonl(dataset_dir / "meta" / "tasks.jsonl")
            if item.get("task")
        ]
        episodes: dict[int, RecordingLibraryEpisode] = {}
        size = sum(
            file.stat().st_size for file in dataset_dir.rglob("*") if file.is_file()
        )
        for video in sorted(dataset_dir.glob("videos/*/observation.images.*/episode_*.mp4")):
            try:
                index = int(video.stem.removeprefix("episode_"))
            except ValueError:
                continue
            video_size = video.stat().st_size
            episode = episodes.setdefault(index, RecordingLibraryEpisode(
                index=index,
                name=video.stem,
                length=(episode_meta.get(index) or {}).get("length"),
                tasks=list((episode_meta.get(index) or {}).get("tasks") or []),
                videos=[],
            ))
            episode.videos.append(RecordingLibraryVideo(
                key=video.parent.name,
                camera=video.parent.name.removeprefix("observation.images."),
                url=f"/api/recording/library/video/{dataset_dir.name}/{video.parent.name}/{video.stem}",
                size_bytes=video_size,
            ))
        for index, meta in episode_meta.items():
            episodes.setdefault(index, RecordingLibraryEpisode(
                index=index,
                name=f"episode_{index:06d}",
                length=meta.get("length"),
                tasks=list(meta.get("tasks") or []),
                videos=[],
            ))
        return RecordingLibraryDataset(
            name=dataset_dir.name,
            path=str(dataset_dir),
            codebase_version=info.get("codebase_version"),
            total_frames=int(info.get("total_frames", 0) or 0),
            fps=info.get("fps"),
            tasks=tasks,
            size_bytes=size,
            modified_at=datetime.fromtimestamp(dataset_dir.stat().st_mtime, timezone.utc),
            episodes=[episodes[index] for index in sorted(episodes)],
        )

    def library_video_path(self, dataset: str, video_key: str, episode: str) -> Path:
        """Resolve a library video file, rejecting anything outside the root."""
        for value, label in ((dataset, "dataset"), (video_key, "video key"), (episode, "episode")):
            if any(char in value for char in ("/", "\\")) or ".." in value:
                raise ValueError(f"invalid {label} name")
        if not video_key.startswith("observation.images."):
            raise ValueError("invalid video key")
        matches = sorted(
            self.root.glob(f"{dataset}/videos/*/{video_key}/{episode}.mp4")
        )
        for candidate in matches:
            resolved = candidate.resolve()
            if resolved.is_file() and resolved.is_relative_to(self.root.resolve()):
                return self._browser_playable(resolved)
        raise KeyError(f"no video {episode!r} for {video_key!r} in dataset {dataset!r}")

    def _browser_playable(self, source: Path) -> Path:
        """Return an H.264 MP4 for browser playback.

        Older recordings were written with the mp4v codec, which browsers
        cannot decode. When ffmpeg is available, transcode once to a cached
        `<episode>.playback.mp4` sibling and serve that; otherwise serve the
        original file unchanged.
        """
        if _is_h264(source):
            return source
        ffmpeg = _ffmpeg_binary()
        if ffmpeg is None:
            return source
        cached = source.with_name(source.stem + ".playback.mp4")
        try:
            if cached.is_file() and cached.stat().st_mtime >= source.stat().st_mtime:
                return cached
        except OSError:
            return source
        tmp = cached.with_name(cached.name + ".tmp")
        try:
            subprocess.run(
                [
                    ffmpeg, "-loglevel", "error", "-y", "-i", str(source),
                    "-an", "-c:v", "libx264", "-preset", "veryfast",
                    "-pix_fmt", "yuv420p", "-movflags", "+faststart", str(tmp),
                ],
                check=True,
                timeout=180,
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
            )
            os.replace(tmp, cached)
            return cached
        except Exception as exc:
            tmp.unlink(missing_ok=True)
            log.warning("video transcode failed", extra={
                "path": str(source), "error": str(exc),
            })
            return source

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
        path.parent.mkdir(parents=True, exist_ok=True)
        image = self._image(frame)
        if image is None:
            raise RuntimeError("camera frame could not be converted for video writing")
        size = (int(image.shape[1]), int(image.shape[0]))
        ffmpeg = _ffmpeg_binary()
        if ffmpeg is not None:
            return _FfmpegVideoWriter(ffmpeg, path, size, fps), "h264"
        log.warning("ffmpeg unavailable; falling back to mp4v which browsers cannot play")
        try:
            import cv2
        except Exception as exc:
            raise RuntimeError(f"OpenCV is unavailable: {exc}") from exc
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
