"""Central device-readiness derivation.

This service does not run a second hardware detector. It combines the shared
hardware monitor, KER service, telemetry service and central camera service
into one authoritative workstation-readiness snapshot.
"""

from __future__ import annotations

import asyncio
from collections.abc import Callable
from datetime import datetime, timezone

from app.cameras.service import CameraService
from app.core.logging import get_logger
from app.schemas.cameras import CameraDevice
from app.schemas.common import CheckStatus, MeasurementState, Mode
from app.schemas.devices import (
    DeviceCategory,
    DeviceReadiness,
    DeviceReadinessState,
    OverallReadinessState,
)
from app.schemas.hardware import CheckReport
from app.schemas.ker import KerPhase, KerStatus
from app.schemas.robot import RobotTelemetry
from app.services.hardware_manager import HardwareManager

log = get_logger("devices")


def _now() -> datetime:
    return datetime.now(timezone.utc)


def _report(
    check_id: str,
    label: str,
    status: CheckStatus,
    message: str,
    *,
    error: str | None = None,
    hint: str | None = None,
    simulated: bool = False,
    checked_at: datetime | None = None,
    last_success_at: datetime | None = None,
    details: dict | None = None,
) -> CheckReport:
    return CheckReport(
        id=check_id,
        label=label,
        status=status,
        message=message,
        error=error,
        hint=hint,
        simulated=simulated,
        checked_at=checked_at,
        last_success_at=last_success_at,
        details=details or {},
    )



class DeviceReadinessService:
    def __init__(
        self,
        manager: HardwareManager,
        *,
        recording_available: Callable[[], tuple[bool, str | None]] | None = None,
    ) -> None:
        self.manager = manager
        self._recording_available = recording_available or (lambda: (False, "recording service unavailable"))
        self._snapshot_lock = asyncio.Lock()

    async def refresh(self) -> DeviceReadiness:
        """Run genuine backend checks; no frontend-only state mutation."""
        await asyncio.gather(
            self.manager.refresh(),
            self.manager.ker.diagnostics(),
            self.manager.cameras.discover(),
        )
        return await self.snapshot()

    async def snapshot(self) -> DeviceReadiness:
        async with self._snapshot_lock:
            try:
                await self.manager.cameras.refresh_if_due()
            except Exception:
                log.exception("camera refresh failed during readiness snapshot")
            status = self.manager.snapshot.status
            diagnostics = self.manager.snapshot.diagnostics
            telemetry = self.manager.telemetry.latest
            ker = self.manager.ker.snapshot()
            camera_snapshot = self.manager.cameras.snapshot()

            checks = {check.id: check for check in diagnostics.checks}
            simulated = status.simulated
            ker_category = self._ker_category(ker, simulated)
            can_category = self._can_category(checks, simulated)
            follower_category = self._follower_category(checks, diagnostics.motors, telemetry, status.mode, simulated)
            cameras_category = self._cameras_category(camera_snapshot.cameras, camera_snapshot.backend_available, camera_snapshot.backend_error)
            controller_category = self._controller_category(status.mode, simulated)
            recording_ready, recording_error = self._recording_available()
            recording_state = self._recording_state(
                recording_ready, recording_error, cameras_category, follower_category, telemetry,
            )

            required = [ker_category, can_category, follower_category]
            if all(category.state is DeviceReadinessState.READY for category in required):
                overall = OverallReadinessState.READY
            elif any(category.state in (
                DeviceReadinessState.READY,
                DeviceReadinessState.CONNECTED,
                DeviceReadinessState.STALE,
            ) for category in required):
                overall = OverallReadinessState.PARTIALLY_READY
            else:
                overall = OverallReadinessState.NOT_READY

            return DeviceReadiness(
                mode=status.mode,
                simulated=simulated,
                provider=status.provider,
                updated_at=_now(),
                overall_state=overall,
                physical_observation=follower_category.state,
                teleoperation=controller_category.state,
                recording=recording_state,
                ker=ker_category,
                can=can_category,
                follower=follower_category,
                cameras=cameras_category,
                controller=controller_category,
                camera_devices=camera_snapshot.cameras,
                robot_connection=status.robot.connection,
            )

    def _ker_category(self, ker: KerStatus, simulated: bool) -> DeviceCategory:
        now = _now()
        reports = [
            _report(
                "ker_usb", "KER USB device",
                CheckStatus.PASS if ker.usb.device is not None else (
                    CheckStatus.UNKNOWN if not ker.usb.checked else CheckStatus.FAIL
                ),
                (
                    f"KER USB {ker.usb.device.usb_id} detected"
                    if ker.usb.device else "KER USB device not detected"
                ),
                hint=ker.usb.hint,
                simulated=simulated,
                checked_at=ker.usb.checked_at or now,
            ),
            _report(
                "ker_communication", "KER communication",
                CheckStatus.PASS if ker.ping.ok is True else (
                    CheckStatus.FAIL if ker.ping.attempted else CheckStatus.UNKNOWN
                ),
                (
                    "KER responded to ping"
                    if ker.ping.ok else "KER communication has not been verified"
                ),
                error=ker.ping.error,
                simulated=simulated,
                checked_at=ker.ping.checked_at,
            ),
            _report(
                "ker_encoder_stream", "KER encoder data",
                CheckStatus.PASS if ker.telemetry is not None and not ker.stream.stale else (
                    CheckStatus.FAIL if ker.stream.state.value == "failed" else CheckStatus.UNKNOWN
                ),
                (
                    f"Encoder data live at {ker.telemetry.rate_hz:.1f} Hz"
                    if ker.telemetry and not ker.stream.stale
                    else "No fresh KER encoder data"
                ),
                error=ker.stream.error,
                hint=ker.hint,
                simulated=simulated,
                checked_at=ker.stream.last_frame_at,
                last_success_at=ker.stream.last_frame_at,
                details={
                    "stream_state": ker.stream.state.value,
                    "frames_received": ker.stream.frames_received,
                    "stale": ker.stream.stale,
                },
            ),
        ]
        if ker.phase is KerPhase.STREAMING and not ker.stream.stale:
            state = DeviceReadinessState.READY
            message = "KER encoder telemetry is live"
        elif ker.stream.stale:
            state = DeviceReadinessState.STALE
            message = "KER stream is open but encoder data is stale"
        elif ker.phase in (KerPhase.CONNECTED, KerPhase.STOPPED):
            state = DeviceReadinessState.CONNECTED
            message = "KER communication is verified; encoder stream is not live"
        elif ker.phase in (KerPhase.USB_DETECTED, KerPhase.DEPENDENCIES_MISSING, KerPhase.PERMISSION_DENIED):
            state = DeviceReadinessState.CONNECTING
            message = "KER is visible but is not ready for encoder telemetry"
        elif ker.phase in (KerPhase.LOST, KerPhase.ERROR):
            state = DeviceReadinessState.ERROR
            message = ker.stream.error or ker.hint or "KER reported an error"
        elif ker.phase is KerPhase.NOT_CHECKED:
            state = DeviceReadinessState.NOT_CHECKED
            message = "KER has not been checked"
        else:
            state = DeviceReadinessState.NOT_DETECTED
            message = "KER USB device is not detected"
        return DeviceCategory(
            id="ker", label="KER Leader", required=True, state=state,
            message=message, hint=ker.hint, checks=reports,
        )

    def _can_category(self, checks: dict[str, CheckReport], simulated: bool) -> DeviceCategory:
        reports = [
            checks["can_adapter"], checks["can_interface"], checks["can_state"],
        ]
        if simulated:
            state = DeviceReadinessState.UNAVAILABLE
            message = "Physical CAN checks are unavailable while the simulated provider is active"
        elif checks["can_state"].status is CheckStatus.PASS:
            state = DeviceReadinessState.READY
            message = "CAN-FD interface is present and operational"
        elif checks["can_interface"].status is CheckStatus.PASS:
            state = DeviceReadinessState.CONNECTED
            message = "CAN interface exists but is not operational"
        elif checks["can_interface"].status is CheckStatus.FAIL:
            state = DeviceReadinessState.NOT_DETECTED
            message = checks["can_interface"].message
        else:
            state = DeviceReadinessState.CONNECTING
            message = checks["can_state"].message
        return DeviceCategory(
            id="can", label="CAN-FD", required=True, state=state,
            message=message, hint=checks["can_state"].hint or checks["can_interface"].hint,
            checks=reports,
        )

    def _follower_category(
        self,
        checks: dict[str, CheckReport],
        motors,
        telemetry: RobotTelemetry | None,
        mode: Mode,
        simulated: bool,
    ) -> DeviceCategory:
        reports = [checks["motor_discovery"], checks["motor_communication"]]
        now = _now()
        faulted = [motor.joint for motor in motors if motor.fault]
        reports.append(_report(
            "motor_faults", "Motor fault state",
            CheckStatus.FAIL if faulted else CheckStatus.PASS if motors else CheckStatus.UNKNOWN,
            (
                "Motor faults reported: " + ", ".join(faulted)
                if faulted else "No motor faults reported" if motors else "Motor fault state not checked"
            ),
            simulated=simulated,
            checked_at=now,
            details={"faulted_joints": faulted},
        ))
        measurement = telemetry.measurement_state if telemetry else MeasurementState.NOT_CHECKED
        measured = sum(1 for motor in (telemetry.motors if telemetry else []) if motor.position_rad is not None)
        reports.append(_report(
            "motor_feedback", "Measured joint feedback",
            (
                CheckStatus.PASS if measurement is MeasurementState.AVAILABLE
                else CheckStatus.FAIL if measurement is MeasurementState.STALE
                else CheckStatus.UNKNOWN
            ),
            (
                f"{measured}/8 measured positions are fresh"
                if measurement is MeasurementState.AVAILABLE
                else f"Measurement state: {measurement.value}"
            ),
            error=telemetry.measurement_error if telemetry else None,
            simulated=simulated,
            checked_at=telemetry.captured_at if telemetry else None,
            last_success_at=telemetry.last_measured_at if telemetry else None,
            details={"measured_motors": measured, "measurement_state": measurement.value},
        ))

        if simulated:
            state = DeviceReadinessState.UNAVAILABLE
            message = "Physical follower checks are unavailable while the simulated provider is active"
        elif measurement is MeasurementState.STALE:
            state = DeviceReadinessState.STALE
            message = "Follower measurements exist but are stale"
        elif measurement is MeasurementState.ERROR:
            state = DeviceReadinessState.ERROR
            message = telemetry.measurement_error or "Follower measurement error"
        elif faulted:
            state = DeviceReadinessState.ERROR
            message = "One or more follower motors report a fault"
        elif measurement is MeasurementState.AVAILABLE and checks["motor_communication"].status is CheckStatus.PASS:
            state = DeviceReadinessState.READY
            message = "Follower motor feedback is live"
        elif checks["motor_communication"].status is CheckStatus.PASS:
            state = DeviceReadinessState.CONNECTED
            message = "Follower motors answer but measured positions are not yet fresh"
        elif checks["motor_communication"].status in (CheckStatus.PENDING, CheckStatus.UNKNOWN):
            state = DeviceReadinessState.CONNECTING
            message = checks["motor_communication"].message
        else:
            state = DeviceReadinessState.NOT_DETECTED
            message = "No usable follower motor feedback"
        return DeviceCategory(
            id="follower", label="OpenArm Follower", required=True, state=state,
            message=message,
            hint=checks["motor_communication"].hint or checks["motor_discovery"].hint,
            checks=reports,
        )

    def _cameras_category(
        self,
        cameras: list[CameraDevice],
        backend_available: bool,
        backend_error: str | None,
    ) -> DeviceCategory:
        configured = [camera for camera in cameras if camera.configured]
        present = [camera for camera in configured if camera.present]
        streaming = [camera for camera in cameras if camera.streaming]
        now = _now()
        reports = [
            _report(
                "camera_backend", "Camera capture backend",
                CheckStatus.PASS if backend_available else CheckStatus.FAIL,
                "OpenCV camera capture is available" if backend_available else "Camera capture backend unavailable",
                error=backend_error,
                checked_at=now,
            ),
            _report(
                "camera_discovery", "Configured camera discovery",
                CheckStatus.PASS if configured and len(present) == len(configured) else (
                    CheckStatus.UNKNOWN if present else CheckStatus.FAIL
                ),
                f"{len(present)}/{len(configured)} configured cameras detected",
                checked_at=now,
                details={"configured": [camera.id for camera in configured]},
            ),
            _report(
                "camera_streaming", "Camera frame verification",
                CheckStatus.PASS if streaming else CheckStatus.UNKNOWN,
                (
                    f"{len(streaming)} camera stream(s) are producing frames"
                    if streaming else "No camera stream is currently producing frames"
                ),
                checked_at=now,
            ),
        ]
        if configured and len(present) == len(configured):
            state = DeviceReadinessState.READY
            message = f"All {len(configured)} configured cameras are detected"
        elif present:
            state = DeviceReadinessState.CONNECTED
            message = f"{len(present)}/{len(configured)} configured cameras are detected"
        elif any(camera.present for camera in cameras):
            state = DeviceReadinessState.CONNECTED
            message = "Unconfigured camera devices are present"
        else:
            state = DeviceReadinessState.UNAVAILABLE
            message = "No configured cameras are detected"
        return DeviceCategory(
            id="cameras", label="Cameras", required=False, state=state,
            message=message, checks=reports,
        )

    def _controller_category(self, mode: Mode, simulated: bool) -> DeviceCategory:
        report = _report(
            "follower_controller", "Follower controller",
            CheckStatus.UNKNOWN,
            "No verified physical follower controller is integrated",
            hint=(
                "The read-only CAN observer cannot send control commands. Add a validated "
                "OpenArm controller owner before physical teleoperation is enabled."
            ),
            simulated=simulated,
            checked_at=_now(),
        )
        return DeviceCategory(
            id="controller", label="Teleoperation Controller", required=True,
            state=DeviceReadinessState.UNAVAILABLE,
            message="Physical teleoperation is unavailable because no verified controller owns the follower",
            hint=report.hint,
            checks=[report],
        )

    @staticmethod
    def _recording_state(
        backend_ready: bool,
        backend_error: str | None,
        cameras: DeviceCategory,
        follower: DeviceCategory,
        telemetry: RobotTelemetry | None,
    ) -> DeviceReadinessState:
        if not backend_ready:
            return DeviceReadinessState.UNAVAILABLE
        telemetry_ready = telemetry is not None and telemetry.measurement_state in (
            MeasurementState.AVAILABLE,
            MeasurementState.STALE,
        )
        follower_ready = follower.state in (
            DeviceReadinessState.READY,
            DeviceReadinessState.CONNECTED,
            DeviceReadinessState.STALE,
        )
        if cameras.state in (DeviceReadinessState.READY, DeviceReadinessState.CONNECTED) and (
            telemetry_ready or follower_ready
        ):
            return DeviceReadinessState.READY
        return DeviceReadinessState.NOT_DETECTED
