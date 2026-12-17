"""Offscreen MuJoCo render of the OpenArm, exposed as a camera.

The virtual camera keeps its own ``MjModel``/``MjData`` copy of the pedestal
scene — it never touches the physics engine's data. Every frame it asks a
pose source for the J1..J8 positions and renders the arm from the scene's
default view. In mujoco mode the pose comes from live physics; in hardware
mode it comes from measured CAN STATE feedback, so the same camera records a
visualization of the physical arm.
"""

from __future__ import annotations

import threading
import time
from collections.abc import Callable
from datetime import datetime, timezone

from .capture import CapturedFrame

VIRTUAL_ARM_ID = "virtual_arm"
VIRTUAL_ARM_DEVICE = "virtual://arm"
VIRTUAL_ARM_MODEL = "openarm_v2_pedestal"
N_JOINTS = 8

PoseSource = Callable[[], tuple[float, ...] | None]


class VirtualArmCapture:
    """Renders the pedestal scene at ``fps`` from the latest arm pose."""

    def __init__(
        self,
        *,
        pose_source: PoseSource,
        width: int,
        height: int,
        fps: float,
        on_frame: Callable[[CapturedFrame], None],
        on_error: Callable[[str], None],
    ) -> None:
        self.width = width
        self.height = height
        self.fps = fps
        self._pose_source = pose_source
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
            target=self._run, name="virtual-arm-render", daemon=True,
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
            import mujoco
            import openarm_mujoco.v2 as oam
        except ImportError as exc:
            self._error = f"virtual arm render needs mujoco + openarm-mujoco: {exc}"
            self._on_error(self._error)
            return

        renderer = None
        sequence = 0
        frame_times: list[float] = []
        self._running = True
        try:
            model = mujoco.MjModel.from_xml_path(str(oam.openarm_pedestal_xml()))
            data = mujoco.MjData(model)
            key_id = mujoco.mj_name2id(model, mujoco.mjtObj.mjOBJ_KEY, "home")
            if key_id >= 0:
                mujoco.mj_resetDataKeyframe(model, data, key_id)

            joint_ids = [
                mujoco.mj_name2id(model, mujoco.mjtObj.mjOBJ_JOINT, f"openarm_right_joint{i}")
                for i in range(1, 8)
            ]
            joint_ids.append(
                mujoco.mj_name2id(model, mujoco.mjtObj.mjOBJ_JOINT, "openarm_right_finger_joint1")
            )
            if any(j < 0 for j in joint_ids):
                raise RuntimeError("pedestal scene is missing right arm joints")
            qpos_idx = [int(model.jnt_qposadr[j]) for j in joint_ids]
            f2 = mujoco.mj_name2id(
                model, mujoco.mjtObj.mjOBJ_JOINT, "openarm_right_finger_joint2"
            )
            finger2_idx = int(model.jnt_qposadr[f2]) if f2 >= 0 else None
            mujoco.mj_forward(model, data)

            # The scene's default offscreen framebuffer is 640x480; grow it so
            # larger capture sizes do not fail renderer creation.
            model.vis.global_.offwidth = max(self.width, model.vis.global_.offwidth)
            model.vis.global_.offheight = max(self.height, model.vis.global_.offheight)
            renderer = mujoco.Renderer(model, height=self.height, width=self.width)
            camera = self._scene_camera(model, mujoco)
            period = 1.0 / max(self.fps, 1.0)

            while not self._stop.is_set():
                tick = time.monotonic()
                pose = self._pose_source()
                if pose is not None:
                    for index, value in enumerate(pose[:N_JOINTS]):
                        data.qpos[qpos_idx[index]] = value
                    if finger2_idx is not None:
                        data.qpos[finger2_idx] = pose[7]
                    mujoco.mj_forward(model, data)
                renderer.update_scene(data, camera=camera)
                rgb = renderer.render()
                sequence += 1
                now = time.monotonic()
                frame_times.append(now)
                del frame_times[:-8]
                measured = (
                    (len(frame_times) - 1) / (frame_times[-1] - frame_times[0])
                    if len(frame_times) > 1 else None
                )
                self._on_frame(CapturedFrame(
                    image=rgb[..., ::-1].copy(),  # cv2 consumers expect BGR
                    captured_at=datetime.now(timezone.utc),
                    sequence=sequence,
                    width=int(rgb.shape[1]),
                    height=int(rgb.shape[0]),
                    fps=measured,
                ))
                time.sleep(max(0.0, period - (time.monotonic() - tick)))
        except Exception as exc:
            self._error = f"{type(exc).__name__}: {exc}"
            self._on_error(self._error)
        finally:
            self._running = False
            if renderer is not None:
                renderer.close()

    @staticmethod
    def _scene_camera(model, mujoco) -> int | str:
        """Prefer a named overview camera; fall back to the free camera."""
        preferred = ("track", "overview", "front", "main")
        names = [
            mujoco.mj_id2name(model, mujoco.mjtObj.mjOBJ_CAMERA, i) or ""
            for i in range(model.ncam)
        ]
        for wanted in preferred:
            for name in names:
                if wanted in name:
                    return name
        return -1
