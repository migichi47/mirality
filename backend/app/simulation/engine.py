"""MuJoCo physics engine for the OpenArm 2.0 pedestal model.

Loads the official ``openarm_mujoco`` scene and steps real dynamics
(``mj_step``) in a dedicated thread. Commands are joint position targets that
the model's position actuators track under physics — nothing is teleported
(unless the whole state is reset to a keyframe).

The engine is deliberately ignorant of CAN, SocketCAN, ``openarm-can-cli``
and every other physical-hardware path. It can only ever move the virtual
model.
"""

import math
import threading
import time
from dataclasses import dataclass
from enum import StrEnum

from app.core.logging import get_logger
from app.schemas.robot import JointLimit, SimEngineState

log = get_logger("simulation")

SCENE = "pedestal"
MODEL_NAME = "openarm_v2_pedestal"
CONTROLLED_ARM = "right"
N_JOINTS = 8  # J1-J7 + J8 gripper (finger_joint1)

GRIPPER_OPEN = -0.785  # finger_joint1 value for fully open fingers
GRIPPER_CLOSED = 0.0

# Home pose for the controlled arm, matching the scene's "home" keyframe.
HOME_POSE = (0.0, 0.0, 0.0, math.pi / 2, 0.0, 0.0, 0.0, 0.0)

# "Lift arm": raises the end-effector ~0.18 m above its home height, measured
# against the model's right_ee_control_point site. All values inside jnt_range.
LIFT_POSE = (0.0, 1.5, 0.0, 0.8, 0.0, 0.0, 0.0, None)  # None = keep gripper target

ACTIONS = ("lift", "home")

_TRACK_EPSILON_RAD = 0.01  # |target - ctrl| below this counts as settled
_MAX_STEPS_PER_TICK = 60   # catch-up cap if the loop is starved


@dataclass(frozen=True)
class SimSnapshot:
    state: SimEngineState
    sim_time_s: float | None
    positions: tuple[float, ...] | None      # qpos of J1..J8
    velocities: tuple[float, ...] | None     # qvel
    accelerations: tuple[float, ...] | None  # qacc
    torques: tuple[float, ...] | None        # qfrc_actuator
    controls: tuple[float, ...] | None       # current ramped ctrl targets
    desired_targets: tuple[float, ...] | None
    contacts: int | None
    ee_position: tuple[float, float, float] | None
    realtime_rate: float | None
    error: str | None


class TargetError(ValueError):
    """Joint target violates count or limits."""


class MujocoEngine:
    """Threaded MuJoCo stepper for one controlled arm (right, motor IDs 1-8)."""

    def __init__(self, *, max_joint_speed: float = 1.0) -> None:
        # Targets ramp toward commands at this speed, keeping motion smooth
        # and bounded instead of snapping servos to a step change.
        self.max_joint_speed = max_joint_speed
        self._state = SimEngineState.STOPPED
        self._error: str | None = None
        self._lock = threading.Lock()
        self._stop_event = threading.Event()
        self._paused = False
        self._thread: threading.Thread | None = None

        self._mujoco = None
        self._model = None
        self._data = None
        self._resolver = None
        self._key_id = -1
        self._ee_site_id = -1
        self._timestep = 0.001
        self._qpos_idx: list[int] = []
        self._dof_idx: list[int] = []
        self._finger2_qpos_idx: int | None = None
        self._limits: list[JointLimit] = []
        self._home_left: list[float] = []

        self._target: list[float] | None = None  # desired J1..J8 targets
        self._last_steps = 0
        self._last_tick = 0.0

    # -- introspection ---------------------------------------------------

    @property
    def state(self) -> SimEngineState:
        return self._state

    @property
    def error(self) -> str | None:
        return self._error

    @property
    def limits(self) -> list[JointLimit]:
        return list(self._limits)

    @property
    def timestep(self) -> float:
        return self._timestep

    @property
    def operational_moving(self) -> bool:
        """True while commanded targets have not been reached."""
        with self._lock:
            if self._target is None or self._data is None:
                return False
            ctrl = [float(self._data.ctrl[a]) for a in self._ctrl_actuators]
            return any(abs(t - c) > _TRACK_EPSILON_RAD for t, c in zip(self._target, ctrl))

    # -- lifecycle --------------------------------------------------------

    def start(self) -> None:
        """Load the model and start the stepping thread. Idempotent."""
        if self._state is SimEngineState.RUNNING:
            return
        if self._state is SimEngineState.PAUSED:
            self.resume()
            return
        if self._model is None:
            self._state = SimEngineState.INITIALIZING
            self._load()
        self._stop_event.clear()
        self._paused = False
        self._state = SimEngineState.RUNNING
        self._thread = threading.Thread(target=self._loop, name="mujoco-step", daemon=True)
        self._thread.start()
        log.info("mujoco engine started", extra={"scene": SCENE, "arm": CONTROLLED_ARM})

    def _load(self) -> None:
        """Import mujoco/openarm_mujoco and parse the scene (blocking, ~1s)."""
        try:
            import mujoco
            import openarm_mujoco.v2 as oam
        except ImportError as exc:
            self._state = SimEngineState.FAULT
            self._error = f"simulation dependencies missing: {exc}"
            raise RuntimeError(
                "MuJoCo or openarm-mujoco is not installed in this environment"
            ) from exc

        self._mujoco = mujoco
        loaders = {"pedestal": oam.openarm_pedestal_xml, "cell": oam.openarm_cell_xml,
                   "demo": oam.openarm_demo_xml}
        model = mujoco.MjModel.from_xml_path(str(loaders[SCENE]()))
        data = mujoco.MjData(model)
        resolver = oam.JointResolver(model)

        self._key_id = mujoco.mj_name2id(model, mujoco.mjtObj.mjOBJ_KEY, "home")
        if self._key_id < 0:
            raise RuntimeError("scene has no 'home' keyframe")
        mujoco.mj_resetDataKeyframe(model, data, self._key_id)
        mujoco.mj_forward(model, data)

        arm = CONTROLLED_ARM
        joint_ids = [
            mujoco.mj_name2id(model, mujoco.mjtObj.mjOBJ_JOINT, f"openarm_{arm}_joint{i}")
            for i in range(1, 8)
        ]
        joint_ids.append(mujoco.mj_name2id(model, mujoco.mjtObj.mjOBJ_JOINT, f"openarm_{arm}_finger_joint1"))
        if any(j < 0 for j in joint_ids):
            raise RuntimeError(f"scene is missing {arm} arm joints")
        self._qpos_idx = [int(model.jnt_qposadr[j]) for j in joint_ids]
        self._dof_idx = [int(model.jnt_dofadr[j]) for j in joint_ids]
        f2 = mujoco.mj_name2id(model, mujoco.mjtObj.mjOBJ_JOINT, f"openarm_{arm}_finger_joint2")
        self._finger2_qpos_idx = int(model.jnt_qposadr[f2]) if f2 >= 0 else None
        self._ee_site_id = mujoco.mj_name2id(model, mujoco.mjtObj.mjOBJ_SITE, f"{arm}_ee_control_point")
        self._timestep = float(model.opt.timestep)

        # Joint limits come from the actuators' ctrlrange (= model joint range).
        names = [f"{arm}_joint{i}_ctrl" for i in range(1, 8)] + [f"{arm}_finger1_ctrl"]
        self._ctrl_actuators = [
            mujoco.mj_name2id(model, mujoco.mjtObj.mjOBJ_ACTUATOR, n) for n in names
        ]
        labels = [f"J{i}" for i in range(1, 8)] + ["J8"]
        self._limits = [
            JointLimit(joint=label, min=float(model.actuator_ctrlrange[a][0]),
                       max=float(model.actuator_ctrlrange[a][1]))
            for label, a in zip(labels, self._ctrl_actuators)
        ]

        home = [float(data.qpos[i]) for i in self._qpos_idx]
        other = "left" if arm == "right" else "right"
        other_idx = [
            mujoco.mj_name2id(model, mujoco.mjtObj.mjOBJ_JOINT, f"openarm_{other}_joint{i}")
            for i in range(1, 8)
        ]
        other_idx.append(mujoco.mj_name2id(model, mujoco.mjtObj.mjOBJ_JOINT, f"openarm_{other}_finger_joint1"))
        self._home_left = [float(data.qpos[model.jnt_qposadr[j]]) for j in other_idx]

        resolver.set_ctrl(data.ctrl, home, arm)
        resolver.set_ctrl(data.ctrl, self._home_left, other)
        mujoco.mj_forward(model, data)

        self._model, self._data, self._resolver = model, data, resolver
        self._target = list(home)
        self._error = None

    def shutdown(self) -> None:
        self._stop_event.set()
        thread = self._thread
        if thread is not None:
            thread.join(timeout=3.0)
            self._thread = None
        if self._state is not SimEngineState.FAULT:
            self._state = SimEngineState.STOPPED
        log.info("mujoco engine stopped")

    # -- stepping ----------------------------------------------------------

    def _loop(self) -> None:
        last = time.monotonic()
        rate_window: list[float] = []
        while not self._stop_event.is_set():
            now = time.monotonic()
            if self._paused or self._state is SimEngineState.FAULT:
                last = now
                time.sleep(0.01)
                continue
            elapsed = now - last
            if elapsed < self._timestep:
                time.sleep(0.0003)
                continue
            steps = min(int(elapsed / self._timestep), _MAX_STEPS_PER_TICK)
            t0 = time.monotonic()
            try:
                with self._lock:
                    for _ in range(steps):
                        self._apply_targets()
                        self._mujoco.mj_step(self._model, self._data)
            except Exception as exc:  # physics fault must not kill the app
                self._state = SimEngineState.FAULT
                self._error = f"{type(exc).__name__}: {exc}"
                log.error("mujoco stepping failed", extra={"error": repr(exc)})
                continue
            cost = time.monotonic() - t0
            if cost > 0:
                rate_window.append(steps / cost)
                rate_window = rate_window[-50:]
                self._last_steps = int(sum(rate_window) / len(rate_window))
            last = now

    def _apply_targets(self) -> None:
        """Ramp ctrl targets toward the commanded pose (rate limited)."""
        assert self._target is not None
        data, model = self._data, self._model
        dt = self._timestep
        for value, actuator, limit in zip(self._target, self._ctrl_actuators, self._limits):
            current = float(data.ctrl[actuator])
            delta = value - current
            max_delta = self.max_joint_speed * dt
            if abs(delta) > max_delta:
                delta = math.copysign(max_delta, delta)
            data.ctrl[actuator] = min(limit.max, max(limit.min, current + delta))
        # The uncontrolled arm is held at its home pose.
        self._resolver.set_ctrl(data.ctrl, self._home_left, "left")

    # -- commands ----------------------------------------------------------

    def _require_running(self) -> None:
        if self._model is None:
            raise RuntimeError("simulation engine is not running")
        if self._state is SimEngineState.FAULT:
            raise RuntimeError(f"simulation engine faulted: {self._error}")

    def _validate(self, targets: list[float]) -> list[float]:
        if len(targets) != N_JOINTS:
            raise TargetError(f"expected {N_JOINTS} joint targets, got {len(targets)}")
        for i, (value, limit) in enumerate(zip(targets, self._limits)):
            if not math.isfinite(value):
                raise TargetError(f"J{i + 1} target must be finite")
            if value < limit.min or value > limit.max:
                raise TargetError(
                    f"{limit.joint} target {value:.3f} outside limits [{limit.min:.3f}, {limit.max:.3f}]"
                )
        return list(targets)

    def set_targets(self, targets: list[float]) -> None:
        self._require_running()
        checked = self._validate(targets)
        with self._lock:
            self._target = checked
        log.info("sim targets set", extra={"targets": [round(t, 3) for t in checked]})

    def set_joint(self, index: int, value: float) -> None:
        self._require_running()
        if not 1 <= index <= N_JOINTS:
            raise TargetError(f"joint index must be 1..{N_JOINTS}")
        with self._lock:
            target = list(self._target)
        target[index - 1] = value
        self.set_targets(target)

    def set_gripper(self, position: float | None = None, action: str | None = None) -> None:
        if action == "open":
            value = GRIPPER_OPEN
        elif action == "close":
            value = GRIPPER_CLOSED
        elif position is not None:
            value = position
        else:
            raise TargetError("gripper command needs a position or an action")
        self.set_joint(N_JOINTS, value)

    def apply_action(self, name: str) -> None:
        if name == "home":
            self.set_targets(list(HOME_POSE))
            return
        if name == "lift":
            with self._lock:
                pose = [t if p is None else p for p, t in zip(LIFT_POSE, self._target)]
            self.set_targets(list(pose))
            return
        raise TargetError(f"unknown action {name!r}")

    def stop_motion(self) -> None:
        """Freeze the arm where it is: commanded targets = current state."""
        self._require_running()
        with self._lock:
            self._target = [float(self._data.ctrl[a]) for a in self._ctrl_actuators]
        log.info("sim motion stopped (holding position)")

    def pause(self) -> None:
        if self._model is not None:
            self._paused = True
            self._state = SimEngineState.PAUSED
            log.info("simulation paused")

    def resume(self) -> None:
        if self._model is not None and self._state is not SimEngineState.FAULT:
            self._paused = False
            self._state = SimEngineState.RUNNING
            log.info("simulation resumed")

    def reset(self) -> None:
        self._require_running()
        with self._lock:
            self._mujoco.mj_resetDataKeyframe(self._model, self._data, self._key_id)
            self._mujoco.mj_forward(self._model, self._data)
            home = [float(self._data.qpos[i]) for i in self._qpos_idx]
            self._target = list(home)
            self._resolver.set_ctrl(self._data.ctrl, home, CONTROLLED_ARM)
            self._resolver.set_ctrl(self._data.ctrl, self._home_left, "left")
        log.info("simulation reset to home keyframe")

    # -- observation ---------------------------------------------------------

    def snapshot(self) -> SimSnapshot:
        if self._model is None:
            return SimSnapshot(
                state=self._state, sim_time_s=None, positions=None, velocities=None,
                accelerations=None, torques=None, controls=None, desired_targets=None,
                contacts=None, ee_position=None, realtime_rate=None, error=self._error,
            )
        with self._lock:
            data = self._data
            positions = tuple(float(data.qpos[i]) for i in self._qpos_idx)
            velocities = tuple(float(data.qvel[i]) for i in self._dof_idx)
            accelerations = tuple(float(data.qacc[i]) for i in self._dof_idx)
            torques = tuple(float(data.qfrc_actuator[i]) for i in self._dof_idx)
            controls = tuple(float(data.ctrl[a]) for a in self._ctrl_actuators)
            ee = (
                tuple(float(v) for v in data.site_xpos[self._ee_site_id])
                if self._ee_site_id >= 0 else None
            )
            return SimSnapshot(
                state=self._state,
                sim_time_s=float(data.time),
                positions=positions,
                velocities=velocities,
                accelerations=accelerations,
                torques=torques,
                controls=controls,
                desired_targets=tuple(self._target),
                contacts=int(data.ncon),
                ee_position=ee,
                realtime_rate=float(self._last_steps),
                error=self._error,
            )
