"""Structured robot state and telemetry endpoints.

These read the same shared monitor snapshot and telemetry frames as
/api/hardware/* — they expose the structured view, they don't probe anything
extra.
"""

from fastapi import APIRouter, Depends

from app.api.deps import get_manager
from app.schemas.hardware import HardwareDiagnostics
from app.schemas.robot import (
    CameraTelemetry,
    CanTelemetry,
    MotorTelemetry,
    RobotStateResponse,
    RobotTelemetry,
)
from app.services.hardware_manager import HardwareManager

router = APIRouter(prefix="/api/robot", tags=["robot"])


async def _frame(manager: HardwareManager) -> RobotTelemetry:
    latest = manager.telemetry.latest
    updated_at = manager.snapshot.status.updated_at
    if latest is not None and (updated_at is None or latest.captured_at >= updated_at):
        return latest
    return await manager.telemetry.build_frame()


@router.get("/state", response_model=RobotStateResponse, summary="Structured robot state summary", include_in_schema=False)
@router.get("/status", response_model=RobotStateResponse, summary="Structured robot status summary")
async def robot_state(manager: HardwareManager = Depends(get_manager)) -> RobotStateResponse:
    frame = await _frame(manager)
    snap = manager.snapshot
    return RobotStateResponse(
        mode=frame.mode,
        simulated=frame.simulated,
        provider=frame.provider,
        source=frame.source,
        measurement_state=frame.measurement_state,
        measurement_error=frame.measurement_error,
        last_measured_at=frame.last_measured_at,
        connection=frame.connection,
        operational=frame.operational,
        calibration_state=frame.calibration_state,
        enabled=snap.status.robot.enabled,
        motors_responding=snap.status.robot.motors.responding_count,
        motors_expected=snap.status.robot.motors.expected,
        leader_streaming=frame.leader.streaming,
        cameras={c.side: c.present for c in frame.cameras},
        can_up=frame.can.up,
        updated_at=snap.status.updated_at,
    )


@router.get("/telemetry", response_model=RobotTelemetry, summary="Full robot telemetry frame")
async def robot_telemetry(manager: HardwareManager = Depends(get_manager)) -> RobotTelemetry:
    return await _frame(manager)


@router.get(
    "/diagnostics",
    response_model=HardwareDiagnostics,
    summary="Robot hardware diagnostics snapshot (same shared snapshot as /api/hardware/diagnostics)",
)
async def robot_diagnostics(manager: HardwareManager = Depends(get_manager)) -> HardwareDiagnostics:
    return manager.snapshot.diagnostics


@router.get("/motors", response_model=list[MotorTelemetry], summary="Per-motor telemetry")
async def robot_motors(manager: HardwareManager = Depends(get_manager)) -> list[MotorTelemetry]:
    return (await _frame(manager)).motors


@router.get("/cameras", response_model=list[CameraTelemetry], summary="Camera telemetry")
async def robot_cameras(manager: HardwareManager = Depends(get_manager)) -> list[CameraTelemetry]:
    return (await _frame(manager)).cameras


@router.get("/can", response_model=CanTelemetry, summary="CAN bus telemetry")
async def robot_can(manager: HardwareManager = Depends(get_manager)) -> CanTelemetry:
    return (await _frame(manager)).can
