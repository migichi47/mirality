"""Telemetry publisher.

Runs one shared loop at ``telemetry_hz`` that reads the provider's latest
telemetry, merges it with the monitor's connection snapshot and publishes an
immutable RobotTelemetry frame to REST and WebSocket consumers.
"""

import asyncio
from datetime import datetime, timezone

from app.core.config import Settings
from app.core.logging import get_logger
from app.hardware.base import JOINT_NAMES, HardwareProvider
from app.schemas.common import CheckStatus, MeasurementState, TelemetrySource
from app.schemas.robot import (
    CameraTelemetry,
    CanTelemetry,
    LeaderTelemetry,
    MotorTelemetry,
    GripperTelemetry,
    RobotTelemetry,
)
from app.services.connection_monitor import ConnectionMonitor

log = get_logger("telemetry")


def _check(diagnostics, check_id: str):
    return next(c for c in diagnostics.checks if c.id == check_id)


def _as_bool(status: CheckStatus) -> bool | None:
    if status is CheckStatus.PASS:
        return True
    if status in (CheckStatus.FAIL, CheckStatus.SKIPPED):
        return False
    return None


class TelemetryService:
    def __init__(
        self,
        provider: HardwareProvider,
        monitor: ConnectionMonitor,
        settings: Settings,
        cameras=None,
    ) -> None:
        self._provider = provider
        self._monitor = monitor
        self._settings = settings
        self._cameras = cameras
        self._latest: RobotTelemetry | None = None
        self._task: asyncio.Task | None = None
        self._closed = False
        self._updated = asyncio.Condition()

    async def start(self) -> None:
        if self._task is None:
            self._closed = False
            self._task = asyncio.create_task(self._loop(), name="telemetry-publisher")
            log.info("telemetry publisher started", extra={"rate_hz": self._settings.telemetry_hz})

    async def stop(self) -> None:
        if self._task is None:
            return
        self._task.cancel()
        try:
            await self._task
        except asyncio.CancelledError:
            pass
        self._task = None
        self._closed = True
        async with self._updated:
            self._updated.notify_all()

    async def _loop(self) -> None:
        period = 1.0 / self._settings.telemetry_hz
        while True:
            try:
                frame = await self.build_frame()
                self._latest = frame
                async with self._updated:
                    self._updated.notify_all()
            except asyncio.CancelledError:
                raise
            except Exception:
                log.exception("telemetry frame build failed")
            await asyncio.sleep(period)

    @property
    def latest(self) -> RobotTelemetry | None:
        return self._latest

    async def wait_for_frame(self, after: datetime | None) -> RobotTelemetry:
        async with self._updated:
            await self._updated.wait_for(
                lambda: self._closed or (
                    self._latest is not None and (after is None or self._latest.captured_at > after)
                )
            )
            if self._closed and (
                self._latest is None or (after is not None and self._latest.captured_at <= after)
            ):
                raise RuntimeError("telemetry publisher stopped")
            assert self._latest is not None
            return self._latest

    async def build_frame(self) -> RobotTelemetry:
        snap = self._monitor.snapshot
        status, diagnostics = snap.status, snap.diagnostics
        ts = await self._provider.read_telemetry()
        now = datetime.now(timezone.utc)

        can_iface = _check(diagnostics, "can_interface")
        can_state = _check(diagnostics, "can_state")
        comm = _check(diagnostics, "motor_communication")
        leader_dev = _check(diagnostics, "leader_device")
        leader_stream = _check(diagnostics, "leader_streaming")
        cam_right = _check(diagnostics, "camera_right")
        cam_left = _check(diagnostics, "camera_left")

        source = ts.source
        if source is TelemetrySource.UNAVAILABLE:
            source = TelemetrySource.SIMULATED if status.simulated else TelemetrySource.PHYSICAL

        can = CanTelemetry(
            interface=self._settings.can_interface,
            exists=_as_bool(can_iface.status),
            up=_as_bool(can_state.status),
            state=can_state.details.get("state"),
            fd=can_state.details.get("fd"),
            bitrate=can_state.details.get("bitrate"),
            data_bitrate=can_state.details.get("data_bitrate"),
            restart_ms=can_state.details.get("restart_ms"),
            last_success_at=comm.last_success_at,
            error=can_state.error or can_iface.error,
            source=source,
        )
        leader = LeaderTelemetry(
            type=self._settings.leader,
            present=_as_bool(leader_dev.status),
            streaming=_as_bool(leader_stream.status),
            rate_hz=leader_stream.details.get("rate_hz"),
            channels=leader_stream.details.get("channels"),
            last_data_at=leader_stream.last_success_at,
            error=leader_stream.error or leader_dev.error,
            source=source,
        )
        camera_devices = {}
        if self._cameras is not None:
            try:
                camera_devices = {
                    camera.id: camera for camera in (await self._cameras.refresh_if_due()).cameras
                }
            except Exception:
                log.exception("central camera discovery failed")

        def camera_telemetry(
            side: str,
            camera_id: str,
            fallback_device: str | None,
            check,
        ) -> CameraTelemetry:
            camera = camera_devices.get(camera_id)
            if camera is None:
                return CameraTelemetry(
                    side=side,
                    id=camera_id,
                    device=fallback_device,
                    present=_as_bool(check.status),
                    error=check.error,
                    source=source,
                )
            return CameraTelemetry(
                side=side,
                id=camera.id,
                name=camera.name,
                role=camera.role,
                device=camera.device_path,
                stable_id=camera.stable_id,
                present=camera.present,
                streaming=camera.streaming,
                fps=camera.fps,
                width=camera.width,
                height=camera.height,
                frame_count=camera.frame_count,
                last_frame_at=camera.last_frame_at,
                error=camera.error or check.error,
                source=TelemetrySource.PHYSICAL if camera.present else TelemetrySource.UNAVAILABLE,
            )

        cameras = [
            camera_telemetry("right", "wrist_right", self._settings.camera_right_device, cam_right),
            camera_telemetry("left", "wrist_left", self._settings.camera_left_device, cam_left),
        ]
        for camera_id, camera in camera_devices.items():
            if camera_id in {"wrist_right", "wrist_left"}:
                continue
            cameras.append(CameraTelemetry(
                side=camera.role,
                id=camera.id,
                name=camera.name,
                role=camera.role,
                device=camera.device_path,
                stable_id=camera.stable_id,
                present=camera.present,
                streaming=camera.streaming,
                fps=camera.fps,
                width=camera.width,
                height=camera.height,
                frame_count=camera.frame_count,
                last_frame_at=camera.last_frame_at,
                error=camera.error,
                source=source,
            ))

        motors: list[MotorTelemetry] = []
        diag_motors = {m.id: m for m in diagnostics.motors}
        for motor_id in self._settings.expected_motor_ids:
            reading = ts.motors.get(motor_id)
            diag = diag_motors.get(motor_id)
            if reading is None and diag is None:
                motors.append(MotorTelemetry(
                    id=motor_id, joint=JOINT_NAMES.get(motor_id, f"ID {motor_id}"),
                    detected=False, responding=False, source=TelemetrySource.UNAVAILABLE,
                ))
                continue
            base = reading if reading is not None else None
            measured_position = base.position_rad if base else diag.position_rad
            commanded_position = base.control if base else diag.control
            position_error = (
                commanded_position - measured_position
                if commanded_position is not None and measured_position is not None
                else None
            )
            motors.append(MotorTelemetry(
                id=motor_id,
                joint=JOINT_NAMES.get(motor_id, f"ID {motor_id}"),
                detected=(base.detected if base else diag.detected),
                responding=(base.responding if base else diag.responding),
                enabled=(base.enabled if base else diag.enabled),
                position_rad=measured_position,
                velocity_rad_s=(base.velocity_rad_s if base else diag.velocity_rad_s),
                acceleration_rad_s2=(base.acceleration_rad_s2 if base else diag.acceleration_rad_s2),
                torque_nm=(base.torque_nm if base else diag.torque_nm),
                control=commanded_position,
                commanded_position_rad=commanded_position,
                position_error_rad=position_error,
                temperature_mos_c=(base.temperature_mos_c if base else diag.temperature_mos_c),
                temperature_rotor_c=(base.temperature_rotor_c if base else diag.temperature_rotor_c),
                fault=(base.fault if base else diag.fault),
                last_feedback_at=ts.motor_feedback_at.get(motor_id) or (diag.last_feedback_at if diag else None),
                source=(source if base is not None else (diag.source if diag else TelemetrySource.UNAVAILABLE)),
            ))

        feedback_times = [value for value in ts.motor_feedback_at.values() if value is not None]
        last_measured_at = max(feedback_times) if feedback_times else None
        if ts.measurement_state is not None:
            measurement_state = ts.measurement_state
        elif last_measured_at is None:
            measurement_state = MeasurementState.UNAVAILABLE
        elif (now - last_measured_at).total_seconds() > ts.stale_after_s:
            measurement_state = MeasurementState.STALE
        else:
            measurement_state = MeasurementState.AVAILABLE

        return RobotTelemetry(
            mode=status.mode,
            simulated=status.simulated,
            provider=status.provider,
            source=source,
            captured_at=now,
            measurement_state=measurement_state,
            measurement_error=ts.measurement_error,
            last_measured_at=last_measured_at,
            stale_after_s=ts.stale_after_s,
            connection=status.robot.connection,
            operational=status.robot.operational,
            calibration_state=status.robot.calibration_state,
            motors=motors,
            can=can,
            leader=leader,
            cameras=cameras,
            gripper=(
                GripperTelemetry(
                    position_rad=ts.motors[8].position_rad if 8 in ts.motors else None,
                    open_fraction=ts.gripper_open_fraction,
                )
                if ts.gripper_open_fraction is not None or 8 in ts.motors
                else None
            ),
            ee_position=list(ts.ee_position) if ts.ee_position else None,
            sim_time_s=ts.sim_time_s,
            contacts=ts.contacts,
        )
