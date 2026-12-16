"""MuJoCo simulation API + telemetry WebSocket.

Simulation commands are only accepted when the active provider implements
``SimulationCapable`` — in hardware or mock mode every command endpoint
answers 409. That is the isolation boundary: simulation controls can never
reach the physical CAN path.
"""

import asyncio

from fastapi import APIRouter, Depends, HTTPException, WebSocket, WebSocketDisconnect

from app.api.deps import get_manager, get_manager_ws
from app.core.logging import get_logger
from app.hardware.base import SimulationCapable
from app.schemas.robot import (
    GripperRequest,
    JointTargetsRequest,
    RobotTelemetryMessage,
    SimActionRequest,
    SimCommandRequest,
    SimCommandResponse,
    SimulationStatus,
)
from app.services.hardware_manager import HardwareManager
from app.simulation.engine import ACTIONS, TargetError

log = get_logger("api.simulation")

router = APIRouter(prefix="/api/simulation", tags=["simulation"])
ws_router = APIRouter()


def _sim(manager: HardwareManager) -> SimulationCapable:
    provider = manager.provider
    if not isinstance(provider, SimulationCapable):
        raise HTTPException(
            status_code=409,
            detail=(
                f"No simulation is active (mode={manager.settings.mode.value}, "
                f"provider={provider.name}). Start the backend with MIRALITY_MODE=mujoco."
            ),
        )
    return provider


@router.get("/status", response_model=SimulationStatus, summary="Simulation engine status")
async def simulation_status(manager: HardwareManager = Depends(get_manager)) -> SimulationStatus:
    return await _sim(manager).sim_status()


@router.post("/command", response_model=SimCommandResponse, summary="Start/pause/resume/reset/stop the simulation")
async def simulation_command(
    body: SimCommandRequest, manager: HardwareManager = Depends(get_manager)
) -> SimCommandResponse:
    status = await _sim(manager).sim_command(body.action)
    if status.error:
        raise HTTPException(status_code=503, detail=status.error)
    return SimCommandResponse(ok=True, message=f"{body.action.value} applied", status=status)


@router.post("/targets", response_model=SimCommandResponse, summary="Set J1-J8 joint targets (rad, limit-checked)")
async def simulation_targets(
    body: JointTargetsRequest, manager: HardwareManager = Depends(get_manager)
) -> SimCommandResponse:
    try:
        status = await _sim(manager).sim_set_targets(body.targets)
    except TargetError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    except RuntimeError as exc:
        raise HTTPException(status_code=503, detail=str(exc)) from exc
    return SimCommandResponse(ok=True, message="joint targets applied", status=status)


@router.post("/gripper", response_model=SimCommandResponse, summary="Open/close the simulated gripper")
async def simulation_gripper(
    body: GripperRequest, manager: HardwareManager = Depends(get_manager)
) -> SimCommandResponse:
    try:
        status = await _sim(manager).sim_set_gripper(position=body.position, action=body.action)
    except TargetError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    except RuntimeError as exc:
        raise HTTPException(status_code=503, detail=str(exc)) from exc
    return SimCommandResponse(ok=True, message="gripper command applied", status=status)


@router.post("/action", response_model=SimCommandResponse, summary="Run a predefined movement (lift, home)")
async def simulation_action(
    body: SimActionRequest, manager: HardwareManager = Depends(get_manager)
) -> SimCommandResponse:
    if body.name not in ACTIONS:
        raise HTTPException(status_code=422, detail=f"unknown action {body.name!r}")
    try:
        status = await _sim(manager).sim_apply_action(body.name)
    except TargetError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    except RuntimeError as exc:
        raise HTTPException(status_code=503, detail=str(exc)) from exc
    return SimCommandResponse(ok=True, message=f"action {body.name} applied", status=status)


@ws_router.websocket("/ws/telemetry")
async def telemetry_socket(websocket: WebSocket, manager: HardwareManager = Depends(get_manager_ws)) -> None:
    origin = websocket.headers.get("origin")
    if origin is not None and origin.rstrip("/") not in manager.settings.cors_origins:
        await websocket.close(code=1008, reason="origin not allowed")
        return
    await websocket.accept()

    async def send_frames() -> None:
        last_sent = None
        while True:
            telemetry = manager.telemetry
            latest = telemetry.latest
            if latest is not None and (last_sent is None or latest.captured_at > last_sent):
                await websocket.send_text(RobotTelemetryMessage(telemetry=latest).model_dump_json())
                last_sent = latest.captured_at
            try:
                frame = await telemetry.wait_for_frame(last_sent)
            except RuntimeError:
                await asyncio.sleep(0.1)
                if telemetry is manager.telemetry:
                    return
                last_sent = None
                continue
            await websocket.send_text(RobotTelemetryMessage(telemetry=frame).model_dump_json())
            last_sent = frame.captured_at

    async def watch_disconnect() -> None:
        while True:
            await websocket.receive_text()

    tasks = {asyncio.create_task(send_frames()), asyncio.create_task(watch_disconnect())}
    try:
        done, _ = await asyncio.wait(tasks, return_when=asyncio.FIRST_COMPLETED)
        for task in done:
            exc = task.exception()
            if exc is not None and not isinstance(exc, (WebSocketDisconnect, RuntimeError)):
                log.error("telemetry websocket failed", extra={"error": repr(exc)})
    finally:
        for task in tasks:
            task.cancel()
        await asyncio.gather(*tasks, return_exceptions=True)
