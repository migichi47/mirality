"""MuJoCo simulation provider — a virtual OpenArm 2.0 with real physics.

Implements the same observation interface as the physical provider plus the
``SimulationCapable`` command interface. Everything reported is simulated:
``simulated = True`` and every check says so. This provider has no code path
to SocketCAN, USB or the OpenArm CLI tools, so simulation commands can never
reach physical hardware.
"""

import asyncio
from datetime import datetime, timezone

from app.core.config import Settings
from app.core.logging import get_logger
from app.hardware.base import (
    CameraSide,
    CheckOutcome,
    HardwareProvider,
    MotorProbe,
    MotorReading,
    Readiness,
    SimulationCapable,
    TelemetrySnapshot,
)
from app.schemas.common import CalibrationState, CheckStatus, ConnectionState, OperationalState, TelemetrySource
from app.simulation.engine import ACTIONS, CONTROLLED_ARM, GRIPPER_OPEN, MODEL_NAME, MujocoEngine, SCENE
from app.schemas.robot import SimCommandAction, SimEngineState, SimulationStatus

log = get_logger("provider.mujoco")

NOT_APPLICABLE = "Not applicable — MuJoCo simulation has no physical devices"


class MujocoSimulationProvider(HardwareProvider, SimulationCapable):
    name = "openarm-mujoco"
    simulated = True
    probes_are_cheap = True
    requires_can_bus = False

    def __init__(self, settings: Settings, engine: MujocoEngine | None = None) -> None:
        self._settings = settings
        self.engine = engine or MujocoEngine(max_joint_speed=settings.sim_max_joint_speed)
        self._start_attempted = False
        self._start_error: str | None = None

    # -- engine lifecycle ---------------------------------------------------

    async def _ensure_engine(self) -> None:
        """Start the engine once, off the event loop (model load is blocking)."""
        if self._start_attempted:
            return
        self._start_attempted = True
        try:
            await asyncio.to_thread(self.engine.start)
        except Exception as exc:
            self._start_error = f"{type(exc).__name__}: {exc}"
            log.error("simulation engine failed to start", extra={"error": self._start_error})

    async def aclose(self) -> None:
        await asyncio.to_thread(self.engine.shutdown)

    def _engine_error(self) -> str | None:
        return self._start_error or self.engine.error

    # -- connection checks --------------------------------------------------

    async def check_can_adapter(self) -> CheckOutcome:
        await self._ensure_engine()
        return CheckOutcome(CheckStatus.SKIPPED, f"{NOT_APPLICABLE} (virtual robot)")

    async def check_can_interface(self) -> CheckOutcome:
        return CheckOutcome(CheckStatus.SKIPPED, f"{NOT_APPLICABLE} (virtual CAN)")

    async def check_can_state(self) -> CheckOutcome:
        return CheckOutcome(CheckStatus.SKIPPED, f"{NOT_APPLICABLE} (virtual CAN)")

    async def probe_motors(self) -> MotorProbe:
        await self._ensure_engine()
        error = self._engine_error()
        if error is not None:
            failure = CheckOutcome.fail(
                "MuJoCo simulation engine is not running", error=error,
                hint="Install simulation dependencies: cd backend && ./run.sh sync",
            )
            return MotorProbe(discovery=failure, communication=failure)

        snap = self.engine.snapshot()
        if snap.state in (SimEngineState.STOPPED, SimEngineState.INITIALIZING):
            pending = CheckOutcome(CheckStatus.UNKNOWN, "MuJoCo engine is still starting")
            return MotorProbe(discovery=pending, communication=pending)

        motors: list[MotorReading] = []
        assert snap.positions is not None
        for i in range(8):
            motors.append(
                MotorReading(
                    id=i + 1,
                    detected=True,
                    responding=True,
                    enabled=snap.state in (SimEngineState.RUNNING, SimEngineState.PAUSED),
                    position_rad=round(snap.positions[i], 5),
                    velocity_rad_s=round(snap.velocities[i], 5),
                    acceleration_rad_s2=round(snap.accelerations[i], 4),
                    torque_nm=round(snap.torques[i], 4),
                    control=round(snap.controls[i], 5),
                )
            )
        discovery = CheckOutcome.ok(
            "MuJoCo: all 8 virtual joints of the right arm are live (simulated)",
            detected_ids=list(range(1, 9)),
        )
        communication = CheckOutcome.ok(
            "MuJoCo physics is stepping; all 8 joints report state (simulated)",
            responding_ids=list(range(1, 9)), contacts=snap.contacts,
        )
        return MotorProbe(discovery=discovery, communication=communication, motors=motors)

    async def check_leader_device(self) -> CheckOutcome:
        return CheckOutcome(CheckStatus.SKIPPED, "No KER — the simulation has no physical leader device")

    async def probe_leader_streaming(self) -> CheckOutcome:
        return CheckOutcome(CheckStatus.SKIPPED, "No KER stream in simulation")

    async def check_camera(self, side: CameraSide) -> CheckOutcome:
        return CheckOutcome.unknown(
            f"Virtual {side} wrist camera exists in the model but image streaming is not wired up",
            hint="The MJCF scene includes camera_wrist_left/right; frame capture is future work",
        )

    async def readiness(self) -> Readiness:
        snap = self.engine.snapshot()
        state = snap.state
        if state is SimEngineState.FAULT:
            operational = OperationalState.FAULT
        elif state is SimEngineState.INITIALIZING:
            operational = OperationalState.INITIALIZING
        elif state is SimEngineState.PAUSED:
            operational = OperationalState.PAUSED
        elif state is SimEngineState.RUNNING:
            operational = (
                OperationalState.OPERATING if self.engine.operational_moving
                else OperationalState.READY
            )
        else:
            operational = OperationalState.IDLE
        return Readiness(
            calibrated=True if snap.positions is not None else None,
            enabled=state in (SimEngineState.RUNNING, SimEngineState.PAUSED),
            operational=operational.value,
            calibration_state=CalibrationState.CALIBRATED.value if snap.positions is not None else None,
        )

    def robot_connection(
        self, checks: dict, responding: int, expected: int
    ) -> ConnectionState | None:
        state = self.engine.state
        if state in (SimEngineState.STOPPED, SimEngineState.INITIALIZING):
            return ConnectionState.CONNECTING
        if state is SimEngineState.FAULT:
            return ConnectionState.DISCONNECTED
        return ConnectionState.CONNECTED if responding == expected else ConnectionState.PARTIAL

    # -- telemetry ------------------------------------------------------------

    async def read_telemetry(self) -> TelemetrySnapshot:
        snap = self.engine.snapshot()
        now = datetime.now(timezone.utc)
        motors: dict[int, MotorReading] = {}
        feedback: dict[int, datetime] = {}
        if snap.positions is not None:
            for i in range(8):
                motors[i + 1] = MotorReading(
                    id=i + 1, detected=True, responding=True,
                    enabled=snap.state in (SimEngineState.RUNNING, SimEngineState.PAUSED),
                    position_rad=snap.positions[i],
                    velocity_rad_s=snap.velocities[i],
                    acceleration_rad_s2=snap.accelerations[i],
                    torque_nm=snap.torques[i],
                    control=snap.controls[i],
                )
                feedback[i + 1] = now
        gripper_fraction = None
        if snap.positions is not None:
            # finger_joint1: -0.785 = open, 0 = closed
            gripper_fraction = min(1.0, max(0.0, abs(snap.positions[7]) / abs(GRIPPER_OPEN)))
        return TelemetrySnapshot(
            source=TelemetrySource.SIMULATED,
            captured_at=now,
            motors=motors,
            motor_feedback_at=feedback,
            sim_time_s=snap.sim_time_s,
            contacts=snap.contacts,
            gripper_open_fraction=gripper_fraction,
            ee_position=snap.ee_position,
        )

    # -- simulation command interface ------------------------------------------

    async def sim_status(self) -> SimulationStatus:
        snap = self.engine.snapshot()
        return SimulationStatus(
            active=True,
            state=snap.state,
            scene=SCENE,
            model=MODEL_NAME,
            arm=CONTROLLED_ARM,
            sim_time_s=snap.sim_time_s,
            physics_hz=round(1.0 / self.engine.timestep, 0) if self.engine.limits else None,
            realtime_rate=snap.realtime_rate,
            contacts=snap.contacts,
            targets=list(snap.desired_targets) if snap.desired_targets else None,
            limits=self.engine.limits,
            actions=list(ACTIONS),
            error=self._engine_error(),
            simulated=True,
        )

    async def sim_command(self, action: SimCommandAction) -> SimulationStatus:
        await self._ensure_engine()
        try:
            if action is SimCommandAction.START:
                await asyncio.to_thread(self.engine.start)
            elif action is SimCommandAction.PAUSE:
                self.engine.pause()
            elif action is SimCommandAction.RESUME:
                self.engine.resume()
            elif action is SimCommandAction.RESET:
                self.engine.reset()
            elif action is SimCommandAction.STOP:
                self.engine.stop_motion()
        except Exception as exc:
            log.error("sim command failed", extra={"action": action.value, "error": repr(exc)})
        return await self.sim_status()

    async def sim_set_targets(self, targets: list[float]) -> SimulationStatus:
        await self._ensure_engine()
        self.engine.set_targets(targets)
        return await self.sim_status()

    async def sim_set_joint(self, index: int, position: float) -> SimulationStatus:
        await self._ensure_engine()
        self.engine.set_joint(index, position)
        return await self.sim_status()

    async def sim_set_gripper(
        self, position: float | None = None, action: str | None = None
    ) -> SimulationStatus:
        await self._ensure_engine()
        self.engine.set_gripper(position=position, action=action)
        return await self.sim_status()

    async def sim_apply_action(self, name: str) -> SimulationStatus:
        await self._ensure_engine()
        self.engine.apply_action(name)
        return await self.sim_status()
