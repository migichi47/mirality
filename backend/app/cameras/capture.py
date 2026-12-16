"""OpenCV-backed UVC camera capture.

One ``OpenCvCameraCapture`` owns one ``cv2.VideoCapture``. Frames are real
camera frames; the service reports an error when OpenCV or the device cannot
produce them.
"""

from __future__ import annotations

import threading
import time
from collections.abc import Callable
from dataclasses import dataclass
from datetime import datetime, timezone
from typing import Any, Protocol


class CameraCaptureError(RuntimeError):
    pass


@dataclass(frozen=True)
class CapturedFrame:
    image: Any
    captured_at: datetime
    sequence: int
    width: int
    height: int
    fps: float | None = None


class CameraCapture(Protocol):
    def start(self) -> None: ...

    def stop(self) -> None: ...

    @property
    def running(self) -> bool: ...

    @property
    def error(self) -> str | None: ...


class OpenCvCameraCapture:
    def __init__(
        self,
        device: str,
        *,
        width: int,
        height: int,
        fps: float,
        on_frame: Callable[[CapturedFrame], None],
        on_error: Callable[[str], None],
    ) -> None:
        self.device = device
        self.width = width
        self.height = height
        self.fps = fps
        self._on_frame = on_frame
        self._on_error = on_error
        self._stop = threading.Event()
        self._thread: threading.Thread | None = None
        self._error: str | None = None
        self._running = False

    @property
    def running(self) -> bool:
        return self._running

    @property
    def error(self) -> str | None:
        return self._error

    def start(self) -> None:
        if self._thread is not None:
            return
        self._stop.clear()
        self._thread = threading.Thread(
            target=self._run,
            name=f"camera-capture-{self.device.rsplit('/', 1)[-1]}",
            daemon=True,
        )
        self._thread.start()

    def stop(self) -> None:
        self._stop.set()
        if self._thread is not None:
            self._thread.join(timeout=3.0)
            self._thread = None
        self._running = False

    def _run(self) -> None:
        try:
            import cv2  # type: ignore[import-not-found]
        except Exception as exc:
            self._error = f"OpenCV is not installed: {exc}"
            self._on_error(self._error)
            return

        capture = None
        sequence = 0
        frame_times: list[float] = []
        self._running = True
        try:
            capture = cv2.VideoCapture(self.device, cv2.CAP_V4L2)
            if not capture.isOpened():
                raise CameraCaptureError(f"OpenCV could not open {self.device}")
            capture.set(cv2.CAP_PROP_FRAME_WIDTH, self.width)
            capture.set(cv2.CAP_PROP_FRAME_HEIGHT, self.height)
            capture.set(cv2.CAP_PROP_FPS, self.fps)

            while not self._stop.is_set():
                ok, image = capture.read()
                now = time.monotonic()
                if not ok or image is None:
                    time.sleep(0.03)
                    continue
                sequence += 1
                frame_times.append(now)
                del frame_times[:-8]
                measured_fps = None
                if len(frame_times) > 1:
                    measured_fps = (len(frame_times) - 1) / (frame_times[-1] - frame_times[0])
                self._on_frame(CapturedFrame(
                    image=image,
                    captured_at=datetime.now(timezone.utc),
                    sequence=sequence,
                    width=int(image.shape[1]),
                    height=int(image.shape[0]),
                    fps=measured_fps or float(capture.get(cv2.CAP_PROP_FPS) or 0) or None,
                ))
        except Exception as exc:
            self._error = f"{type(exc).__name__}: {exc}"
            self._on_error(self._error)
        finally:
            self._running = False
            if capture is not None:
                capture.release()


def opencv_available() -> tuple[bool, str | None]:
    try:
        import cv2  # noqa: F401
    except Exception as exc:
        return False, f"OpenCV is not installed: {exc}"
    return True, None
