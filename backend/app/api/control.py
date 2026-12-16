"""Runtime operating-mode and teleoperation status APIs.

The physical observer remains read-only. These endpoints deliberately report
physical teleoperation as unavailable until a verified follower controller is
integrated; they never send motor commands.
"""

from fastapi import APIRouter, Depends, HTTPException

from app.api.deps import get_devices, get_manager, get_recording
from app.recording.service import RecordingService
from app.schemas.common import Mode
from app.schemas.control import (
    OperatingModeRequest,
    OperatingModeResponse,
    OperatingModeStatus,
    TeleoperationActionResponse,
    TeleoperationState,
    TeleoperationStatus,
)
from app.schemas.recording import RecordingSessionState
from app.services.device_readiness import DeviceReadinessService
from app.services.hardware_manager import HardwareManager

router = APIRouter(prefix="/api/control", tags=["control"])


def _teleoperation_status(manager: HardwareManager) -> TeleoperationStatus:
    hardware_mode = manager.settings.mode is Mode.HARDWARE
    telemetry = manager.telemetry.latest
    faults = [
        motor.joint for motor in (telemetry.motors if telemetry else [])
        if motor.fault
    ]
    return TeleoperationStatus(
        state=TeleoperationState.UNAVAILABLE,
        available=False,
        reason=(
            "physical teleoperation is unavailable because no verified follower controller is integrated"
            if hardware_mode
            else "physical teleoperation requires physical operating mode"
        ),
        leader_last_data_at=manager.ker.snapshot().stream.last_frame_at,
        follower_last_measured_at=telemetry.last_measured_at if telemetry else None,
        controller_health="unavailable",
        faults=faults,
    )


async def _mode_status(manager: HardwareManager) -> OperatingModeStatus:
    return OperatingModeStatus(
        active_mode=manager.settings.mode,
        startup_mode=manager.startup_mode,
        provider=manager.provider.name,
        simulated=manager.provider.simulated,
        switching=manager.switching,
        can_control_physical=False,
        teleoperation=_teleoperation_status(manager),
        last_switch_at=manager.last_switch_at,
        error=manager.switch_error,
    )


@router.get("/mode", response_model=OperatingModeStatus, summary="Current robot-state operating mode")
async def operating_mode(manager: HardwareManager = Depends(get_manager)) -> OperatingModeStatus:
    return await _mode_status(manager)


@router.post("/mode", response_model=OperatingModeResponse, summary="Switch between MuJoCo and physical observation")
async def switch_mode(
    request: OperatingModeRequest,
    manager: HardwareManager = Depends(get_manager),
    recording: RecordingService = Depends(get_recording),
) -> OperatingModeResponse:
    previous = manager.settings.mode
    requested = Mode(request.mode.value)
    active_recordings = [
        session for session in recording.sessions()
        if session.state in (RecordingSessionState.RECORDING, RecordingSessionState.STOPPING)
    ]
    if active_recordings:
        raise HTTPException(status_code=409, detail="stop the active recording before switching operating mode")
    if requested is Mode.SIMULATION:
        raise HTTPException(status_code=422, detail="runtime mode must be 'mujoco' or 'hardware'")
    if requested is previous:
        return OperatingModeResponse(
            ok=True,
            message=f"provider already runs in {requested.value} mode",
            status=await _mode_status(manager),
        )
    try:
        await manager.set_mode(requested)
    except Exception as exc:
        raise HTTPException(status_code=409, detail=f"mode switch failed: {exc}") from exc
    status = await _mode_status(manager)
    if status.simulated and requested is Mode.HARDWARE:
        raise HTTPException(status_code=500, detail="physical mode silently fell back to simulation")
    return OperatingModeResponse(
        ok=True,
        message=f"provider switched from {previous.value} to {requested.value}",
        status=status,
    )


@router.get("/teleoperation", response_model=TeleoperationStatus, summary="Physical teleoperation status")
async def teleoperation_status(manager: HardwareManager = Depends(get_manager)) -> TeleoperationStatus:
    return _teleoperation_status(manager)


@router.post("/teleoperation/start", response_model=TeleoperationActionResponse, summary="Request physical teleoperation")
async def start_teleoperation(
    manager: HardwareManager = Depends(get_manager),
    devices: DeviceReadinessService = Depends(get_devices),
) -> TeleoperationActionResponse:
    readiness = await devices.snapshot()
    missing = [
        category.label
        for category in (readiness.ker, readiness.can, readiness.follower, readiness.controller)
        if category.state.value != "ready"
    ]
    status = _teleoperation_status(manager)
    reason = (
        "physical teleoperation is blocked: " + ", ".join(missing)
        if missing
        else status.reason
    )
    raise HTTPException(status_code=409, detail=reason)


@router.post("/teleoperation/stop", response_model=TeleoperationActionResponse, summary="Stop physical teleoperation")
async def stop_teleoperation(manager: HardwareManager = Depends(get_manager)) -> TeleoperationActionResponse:
    status = _teleoperation_status(manager)
    return TeleoperationActionResponse(
        ok=True,
        message="no physical teleoperation session is active",
        status=status,
    )
