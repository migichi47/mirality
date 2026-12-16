import asyncio

from fastapi import APIRouter, Depends, WebSocket, WebSocketDisconnect

from app.api.deps import get_manager, get_manager_ws
from app.core.logging import get_logger
from app.schemas.hardware import (
    HardwareConfig,
    HardwareDiagnostics,
    HardwareSnapshotMessage,
    HardwareStatus,
)
from app.services.connection_monitor import Snapshot
from app.services.hardware_manager import HardwareManager

log = get_logger("api.hardware")

router = APIRouter(prefix="/api/hardware", tags=["hardware"])
ws_router = APIRouter()


@router.get("/status", response_model=HardwareStatus, summary="Robot, leader and camera connection status")
async def hardware_status(manager: HardwareManager = Depends(get_manager)) -> HardwareStatus:
    return manager.snapshot.status


@router.get(
    "/diagnostics",
    response_model=HardwareDiagnostics,
    summary="Individual connection checks with timestamps, errors and hints",
)
async def hardware_diagnostics(manager: HardwareManager = Depends(get_manager)) -> HardwareDiagnostics:
    return manager.snapshot.diagnostics


@router.get("/config", response_model=HardwareConfig, summary="Active hardware configuration")
async def hardware_config(manager: HardwareManager = Depends(get_manager)) -> HardwareConfig:
    return manager.config()


@router.post(
    "/refresh",
    response_model=HardwareDiagnostics,
    summary="Run all read-only connection checks now (never enables or moves the robot)",
)
async def hardware_refresh(manager: HardwareManager = Depends(get_manager)) -> HardwareDiagnostics:
    return (await manager.refresh()).diagnostics


def _message(snapshot: Snapshot) -> str:
    return HardwareSnapshotMessage(status=snapshot.status, diagnostics=snapshot.diagnostics).model_dump_json()


@ws_router.websocket("/ws/hardware")
async def hardware_socket(websocket: WebSocket, manager: HardwareManager = Depends(get_manager_ws)) -> None:
    origin = websocket.headers.get("origin")
    if origin is not None and origin.rstrip("/") not in manager.settings.cors_origins:
        await websocket.close(code=1008, reason="origin not allowed")
        return
    await websocket.accept()

    async def send_updates() -> None:
        snapshot = manager.snapshot
        await websocket.send_text(_message(snapshot))
        while True:
            monitor = manager.monitor
            try:
                snapshot = await monitor.wait_for_update(snapshot.version)
            except RuntimeError:
                await asyncio.sleep(0.1)
                if monitor is manager.monitor:
                    return
                snapshot = manager.snapshot
            await websocket.send_text(_message(snapshot))

    async def watch_disconnect() -> None:
        while True:
            await websocket.receive_text()

    tasks = {asyncio.create_task(send_updates()), asyncio.create_task(watch_disconnect())}
    try:
        done, _ = await asyncio.wait(tasks, return_when=asyncio.FIRST_COMPLETED)
        for task in done:
            exc = task.exception()
            if exc is not None and not isinstance(exc, (WebSocketDisconnect, RuntimeError)):
                log.error("hardware websocket failed", extra={"error": repr(exc)})
    finally:
        for task in tasks:
            task.cancel()
        await asyncio.gather(*tasks, return_exceptions=True)
