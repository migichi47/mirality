"""Central camera discovery and capture service.

Configured udev aliases are authoritative roles; unconfigured ``/dev/video*``
nodes get a stable sysfs identity instead of being treated as wrist/head
cameras solely by temporary numbering. One capture object owns each opened
camera and is shared by MJPEG previews and recording sessions.
"""

from __future__ import annotations

import asyncio
import hashlib
import json
import queue
import re
import stat
import threading
import time
from collections.abc import Callable, Iterator
from dataclasses import dataclass, field
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from app.core.config import Settings
from app.core.logging import get_logger
from app.schemas.cameras import CameraDevice, CameraSnapshot
from app.services.process_manager import ProcessError, ProcessManager

from .capture import CameraCapture, CapturedFrame, OpenCvCameraCapture, opencv_available
from .virtual_arm import (
    VIRTUAL_ARM_DEVICE,
    VIRTUAL_ARM_ID,
    VIRTUAL_ARM_MODEL,
    PoseSource,
    VirtualArmCapture,
)

log = get_logger("cameras")

DISCOVERY_INTERVAL_S = 5.0
WINDOWS_SCAN_INTERVAL_S = 30.0
FRAME_STALE_AFTER_S = 2.0
SUBSCRIBER_QUEUE_SIZE = 2
POWERSHELL = "powershell.exe"
CAMERA_EXECUTABLES = (POWERSHELL,)
_PS_CAMERA_QUERY = (
    "@(Get-PnpDevice -Class CAMERA -ErrorAction SilentlyContinue | "
    "Select-Object -Property FriendlyName,Status,InstanceId) | ConvertTo-Json -Compress"
)


class CameraError(RuntimeError):
    pass


class CameraNotFound(CameraError):
    pass


class CameraUnavailable(CameraError):
    pass


@dataclass(frozen=True)
class ConfiguredCamera:
    id: str
    name: str
    role: str
    device_path: str | None
    required: bool = False


@dataclass
class CameraRuntime:
    device: CameraDevice
    actual_path: str | None = None
    capture: CameraCapture | None = None
    latest: CapturedFrame | None = None
    subscribers: list[queue.Queue[CapturedFrame]] = field(default_factory=list)
    error: str | None = None


CaptureFactory = Callable[
    [str, int, int, float, Callable[[CapturedFrame], None], Callable[[str], None]],
    CameraCapture,
]


def _now() -> datetime:
    return datetime.now(timezone.utc)


def _read(path: Path) -> str | None:
    try:
        return path.read_text().strip()
    except OSError:
        return None


def _slug(value: str) -> str:
    slug = re.sub(r"[^a-zA-Z0-9_.-]+", "_", value).strip("_")
    return slug or "camera"


def _opencv_factory(
    device: str,
    width: int,
    height: int,
    fps: float,
    on_frame: Callable[[CapturedFrame], None],
    on_error: Callable[[str], None],
) -> CameraCapture:
    return OpenCvCameraCapture(
        device, width=width, height=height, fps=fps,
        on_frame=on_frame, on_error=on_error,
    )


class CameraService:
    def __init__(
        self,
        settings: Settings,
        *,
        dev_root: Path = Path("/dev"),
        sysfs_root: Path = Path("/sys"),
        capture_factory: CaptureFactory = _opencv_factory,
        require_char_device: bool = True,
        discovery_interval_s: float = DISCOVERY_INTERVAL_S,
        runner: ProcessManager | None = None,
        virtual_pose_source: PoseSource | None = None,
    ) -> None:
        self.settings = settings
        self._virtual_pose_source = virtual_pose_source
        self._dev = dev_root
        self._sysfs = sysfs_root
        self._capture_factory = capture_factory
        self._require_char_device = require_char_device
        self._discovery_interval_s = discovery_interval_s
        self._runner = runner
        self._devices: dict[str, CameraRuntime] = {}
        self._windows_cache: dict[str, CameraRuntime] = {}
        self._windows_last = 0.0
        self._windows_error: str | None = None
        self._last_discovery = 0.0
        self._lock = asyncio.Lock()
        self._runtime_lock = threading.Lock()
        self._updated_at = _now()
        self._backend_available, self._backend_error = opencv_available()

    @property
    def capture_backend_available(self) -> bool:
        return self._backend_available

    @property
    def capture_backend_error(self) -> str | None:
        return self._backend_error

    def configured_cameras(self) -> list[ConfiguredCamera]:
        settings = self.settings
        configured = [
            ConfiguredCamera(
                id="wrist_right",
                name="Right wrist Arducam B0495",
                role="wrist_right",
                device_path=settings.camera_right_device,
            ),
            ConfiguredCamera(
                id="wrist_left",
                name="Left wrist Arducam B0495",
                role="wrist_left",
                device_path=settings.camera_left_device,
            ),
        ]
        if settings.camera_head_stereo_device:
            configured.append(ConfiguredCamera(
                id="head_stereo",
                name="Head stereo camera",
                role="head_stereo",
                device_path=settings.camera_head_stereo_device,
            ))
        if settings.camera_ceiling_device:
            configured.append(ConfiguredCamera(
                id="ceiling",
                name="Ceiling camera",
                role="ceiling",
                device_path=settings.camera_ceiling_device,
            ))
        return configured

    def snapshot(self) -> CameraSnapshot:
        with self._runtime_lock:
            cameras = [self._public_device(runtime) for runtime in self._devices.values()]
        return CameraSnapshot(
            backend_available=self._backend_available,
            backend_error=self._backend_error,
            updated_at=self._updated_at,
            cameras=sorted(cameras, key=lambda camera: (not camera.configured, camera.role, camera.id)),
        )

    async def refresh_if_due(self) -> CameraSnapshot:
        if time.monotonic() - self._last_discovery >= self._discovery_interval_s:
            return await self.discover()
        return self.snapshot()

    async def discover(self) -> CameraSnapshot:
        async with self._lock:
            configured = self.configured_cameras()
            by_id = self._by_id_links()
            seen_actual: set[Path] = set()
            next_devices: dict[str, CameraRuntime] = {}

            for spec in configured:
                runtime = self._configured_runtime(spec, by_id, seen_actual)
                next_devices[runtime.device.id] = runtime

            for node in sorted(self._dev.glob("video*")):
                actual = node.resolve() if node.exists() else node
                if actual in seen_actual:
                    continue
                meta = self._node_metadata(node)
                stable = by_id.get(actual) or meta["stable_id"]
                camera_id = _slug(f"camera_{stable or node.name}")
                runtime = CameraRuntime(device=CameraDevice(
                    id=camera_id,
                    name=meta["name"] or node.name,
                    role="unassigned",
                    device_path=str(node),
                    stable_id=stable,
                    configured=False,
                    required=False,
                    present=True,
                    state="detected",
                    preview_url=f"/api/cameras/{camera_id}/preview.mjpeg",
                ), actual_path=str(node))
                next_devices[camera_id] = self._merge_runtime(runtime)

            for camera_id, runtime in (await self._windows_runtimes()).items():
                next_devices.setdefault(camera_id, runtime)

            next_devices[VIRTUAL_ARM_ID] = self._merge_runtime(self._virtual_runtime())

            with self._runtime_lock:
                self._devices = next_devices
            self._last_discovery = time.monotonic()
            self._updated_at = _now()
            return self.snapshot()

    async def _windows_runtimes(self) -> dict[str, CameraRuntime]:
        """Cameras visible to Windows but not attached to WSL.

        Listed so the UI can show the full Windows camera inventory. They are
        never marked present: capture requires usbipd-win passthrough, after
        which the device appears as a normal ``/dev/video*`` node instead.
        """
        if self._runner is None or not self._runner.available(POWERSHELL):
            self._windows_cache = {}
            return self._windows_cache
        if time.monotonic() - self._windows_last < WINDOWS_SCAN_INTERVAL_S:
            return self._windows_cache
        self._windows_last = time.monotonic()
        try:
            result = await self._runner.run(
                (POWERSHELL, "-NoProfile", "-NonInteractive", "-Command", _PS_CAMERA_QUERY),
                timeout=8.0,
            )
        except ProcessError as exc:
            self._windows_error = str(exc)
            return self._windows_cache
        if not result.ok:
            self._windows_error = result.stderr.strip() or "Windows camera query failed"
            return self._windows_cache
        try:
            payload = json.loads(result.stdout or "[]")
        except ValueError as exc:
            self._windows_error = f"could not parse Windows camera list: {exc}"
            return self._windows_cache
        if isinstance(payload, dict):
            payload = [payload]
        runtimes: dict[str, CameraRuntime] = {}
        for item in payload if isinstance(payload, list) else []:
            if not isinstance(item, dict):
                continue
            instance = str(item.get("InstanceId") or "").strip()
            name = str(item.get("FriendlyName") or "Windows camera").strip()
            status = str(item.get("Status") or "").strip()
            camera_id = f"windows_{hashlib.sha1((instance or name).encode()).hexdigest()[:10]}"
            error = (
                "detected by Windows but not available inside WSL; attach it with usbipd-win to record"
                if status.lower() in {"ok", "enabled"}
                else f"Windows reports status {status or 'unknown'}; the device is not usable"
            )
            runtimes[camera_id] = CameraRuntime(device=CameraDevice(
                id=camera_id,
                name=name,
                role="windows",
                device_path=None,
                stable_id=instance or None,
                configured=False,
                required=False,
                present=False,
                state="unavailable",
                error=error,
                preview_url=None,
            ))
        self._windows_error = None
        self._windows_cache = runtimes
        return runtimes

    def _virtual_runtime(self) -> CameraRuntime:
        """The offscreen MuJoCo render of the arm, recordable like a camera.

        Present whenever a pose source is wired (telemetry exists in every
        mode). In mujoco mode it mirrors live physics; in hardware mode it
        renders measured joint feedback, and it works with no physical
        cameras at all.
        """
        available = self._virtual_pose_source is not None
        return CameraRuntime(device=CameraDevice(
            id=VIRTUAL_ARM_ID,
            name="Virtual arm (MuJoCo render)",
            role="virtual_arm",
            device_path=VIRTUAL_ARM_DEVICE,
            stable_id=VIRTUAL_ARM_MODEL,
            configured=False,
            required=False,
            present=available,
            state="detected" if available else "unavailable",
            error=None if available else "no arm pose source is available to render",
            preview_url=f"/api/cameras/{VIRTUAL_ARM_ID}/preview.mjpeg",
        ), actual_path=VIRTUAL_ARM_DEVICE)

    def _merge_runtime(self, runtime: CameraRuntime) -> CameraRuntime:
        old = self._devices.get(runtime.device.id)
        if old is None:
            return runtime
        old.device = runtime.device.model_copy(update={
            "last_frame_at": old.latest.captured_at if old.latest else old.device.last_frame_at,
            "frame_count": old.latest.sequence if old.latest else old.device.frame_count,
            "fps": old.latest.fps if old.latest else old.device.fps,
            "width": old.latest.width if old.latest else old.device.width,
            "height": old.latest.height if old.latest else old.device.height,
            "error": old.error or runtime.device.error,
        })
        return old

    def _configured_runtime(
        self,
        spec: ConfiguredCamera,
        by_id: dict[Path, str],
        seen_actual: set[Path],
    ) -> CameraRuntime:
        path = self._dev / spec.device_path.removeprefix("/dev/") if spec.device_path else None
        present = path is not None and path.exists()
        error = None
        actual = path.resolve() if present else None
        if present:
            seen_actual.add(actual)
            if self._require_char_device and not stat.S_ISCHR(path.stat().st_mode):
                present = False
                error = f"{spec.device_path} exists but is not a character video device"
        meta = self._node_metadata(actual) if actual else {"name": spec.name, "stable_id": None}
        stable = by_id.get(actual) if actual else None
        runtime = CameraRuntime(
            device=CameraDevice(
                id=spec.id,
                name=spec.name,
                role=spec.role,
                device_path=spec.device_path,
                stable_id=stable or meta["stable_id"],
                configured=True,
                required=spec.required,
                present=present,
                state="error" if error else ("detected" if present else "missing"),
                error=error,
                preview_url=f"/api/cameras/{spec.id}/preview.mjpeg",
            ),
            actual_path=str(actual) if actual else None,
        )
        return self._merge_runtime(runtime)

    def _by_id_links(self) -> dict[Path, str]:
        links: dict[Path, str] = {}
        for root_name in ("v4l/by-id", "v4l/by-path"):
            root = self._dev / root_name
            if not root.is_dir():
                continue
            for link in root.iterdir():
                try:
                    target = (link.parent / link.readlink()).resolve()
                except OSError:
                    continue
                links.setdefault(target, link.name)
        return links

    def _node_metadata(self, node: Path) -> dict[str, str | None]:
        sys_node = self._sysfs / "class" / "video4linux" / node.name
        name = _read(sys_node / "name")
        device = sys_node / "device"
        vendor = product = serial = None
        if device.exists():
            real = device.resolve()
            for candidate in (real, *real.parents):
                vendor = vendor or _read(candidate / "idVendor")
                product = product or _read(candidate / "idProduct")
                serial = serial or _read(candidate / "serial")
                if vendor and product and serial:
                    break
            if not name:
                name = _read(real / "product")
            bus = real.name
        else:
            bus = node.name
        stable_parts = [part for part in (vendor, product, serial or bus) if part]
        return {
            "name": name,
            "stable_id": ":".join(stable_parts) if stable_parts else None,
        }

    def get(self, camera_id: str) -> CameraDevice:
        with self._runtime_lock:
            runtime = self._devices.get(camera_id)
            if runtime is None:
                raise CameraNotFound(f"camera {camera_id!r} is not configured or discovered")
            return self._public_device(runtime)

    def _runtime(self, camera_id: str) -> CameraRuntime:
        runtime = self._devices.get(camera_id)
        if runtime is None:
            raise CameraNotFound(f"camera {camera_id!r} is not configured or discovered")
        return runtime

    def _public_device(self, runtime: CameraRuntime) -> CameraDevice:
        latest = runtime.latest
        streaming = runtime.capture is not None and runtime.capture.running and latest is not None
        stale = latest is not None and time.monotonic() - getattr(latest, "monotonic_at", 0) > FRAME_STALE_AFTER_S
        state = runtime.device.state
        if runtime.error:
            state = "error"
        elif streaming and stale:
            state = "stale"
        elif streaming:
            state = "streaming"
        elif runtime.capture is not None and runtime.capture.running:
            state = "connecting"
        return runtime.device.model_copy(update={
            "state": state,
            "streaming": bool(streaming and not stale),
            "fps": latest.fps if latest else runtime.device.fps,
            "width": latest.width if latest else runtime.device.width,
            "height": latest.height if latest else runtime.device.height,
            "frame_count": latest.sequence if latest else runtime.device.frame_count,
            "last_frame_at": latest.captured_at if latest else runtime.device.last_frame_at,
            "error": runtime.error or (runtime.capture.error if runtime.capture else runtime.device.error),
        })

    def _on_frame(self, camera_id: str, frame: CapturedFrame) -> None:
        with self._runtime_lock:
            runtime = self._devices.get(camera_id)
            if runtime is None:
                return
            object.__setattr__(frame, "monotonic_at", time.monotonic())
            runtime.latest = frame
            runtime.error = None
            for subscriber in runtime.subscribers:
                try:
                    if subscriber.full():
                        subscriber.get_nowait()
                    subscriber.put_nowait(frame)
                except queue.Full:
                    pass
        self._updated_at = _now()

    def _on_error(self, camera_id: str, error: str) -> None:
        with self._runtime_lock:
            runtime = self._devices.get(camera_id)
            if runtime is not None:
                runtime.error = error
        self._updated_at = _now()

    async def start_stream(self, camera_id: str) -> CameraDevice:
        runtime = self._runtime(camera_id)
        if not runtime.device.present or not runtime.actual_path:
            raise CameraUnavailable(f"camera {camera_id!r} is not connected")
        if not self._backend_available:
            raise CameraUnavailable(self._backend_error or "camera capture backend is unavailable")
        if runtime.capture is None or not runtime.capture.running:
            runtime.error = None
            if runtime.actual_path == VIRTUAL_ARM_DEVICE:
                if self._virtual_pose_source is None:
                    raise CameraUnavailable("virtual arm has no pose source to render")
                runtime.capture = VirtualArmCapture(
                    pose_source=self._virtual_pose_source,
                    width=self.settings.camera_capture_width,
                    height=self.settings.camera_capture_height,
                    fps=self.settings.camera_capture_fps,
                    on_frame=lambda frame: self._on_frame(camera_id, frame),
                    on_error=lambda error: self._on_error(camera_id, error),
                )
            else:
                runtime.capture = self._capture_factory(
                    runtime.actual_path,
                    self.settings.camera_capture_width,
                    self.settings.camera_capture_height,
                    self.settings.camera_capture_fps,
                    lambda frame: self._on_frame(camera_id, frame),
                    lambda error: self._on_error(camera_id, error),
                )
            runtime.capture.start()
        return self.get(camera_id)

    async def stop_stream(self, camera_id: str) -> CameraDevice:
        runtime = self._runtime(camera_id)
        if runtime.capture is not None:
            runtime.capture.stop()
            runtime.capture = None
        return self.get(camera_id)

    def subscribe(self, camera_id: str) -> queue.Queue[CapturedFrame]:
        runtime = self._runtime(camera_id)
        subscriber: queue.Queue[CapturedFrame] = queue.Queue(maxsize=SUBSCRIBER_QUEUE_SIZE)
        runtime.subscribers.append(subscriber)
        return subscriber

    def unsubscribe(self, camera_id: str, subscriber: queue.Queue[CapturedFrame]) -> None:
        runtime = self._devices.get(camera_id)
        if runtime is not None and subscriber in runtime.subscribers:
            runtime.subscribers.remove(subscriber)

    def latest_frame(self, camera_id: str) -> CapturedFrame | None:
        runtime = self._devices.get(camera_id)
        return runtime.latest if runtime else None

    async def wait_for_frame(self, camera_id: str, timeout_s: float = 3.0) -> CapturedFrame:
        subscriber = self.subscribe(camera_id)
        try:
            frame = await asyncio.to_thread(subscriber.get, True, timeout_s)
            return frame
        except queue.Empty as exc:
            device = self.get(camera_id)
            raise CameraUnavailable(
                device.error or f"camera {camera_id!r} produced no frame within {timeout_s:.1f}s"
            ) from exc
        finally:
            self.unsubscribe(camera_id, subscriber)

    def mjpeg_frames(self, camera_id: str) -> Iterator[bytes]:
        subscriber = self.subscribe(camera_id)
        try:
            while True:
                frame = subscriber.get()
                yield (
                    b"--mirality\r\nContent-Type: image/jpeg\r\n\r\n"
                    + self._jpeg(frame)
                    + b"\r\n"
                )
        finally:
            self.unsubscribe(camera_id, subscriber)

    @staticmethod
    def _jpeg(frame: CapturedFrame) -> bytes:
        if isinstance(frame.image, (bytes, bytearray)):
            return bytes(frame.image)
        try:
            import cv2  # type: ignore[import-not-found]
        except Exception as exc:
            raise CameraUnavailable(f"OpenCV JPEG encoding is unavailable: {exc}") from exc
        ok, encoded = cv2.imencode(".jpg", frame.image, [cv2.IMWRITE_JPEG_QUALITY, 85])
        if not ok:
            raise CameraUnavailable("camera frame could not be encoded as JPEG")
        return encoded.tobytes()

    async def aclose(self) -> None:
        for runtime in list(self._devices.values()):
            if runtime.capture is not None:
                runtime.capture.stop()
                runtime.capture = None
