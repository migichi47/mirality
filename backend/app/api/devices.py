"""Central device-readiness API."""

import asyncio

from fastapi import APIRouter, Depends, WebSocket, WebSocketDisconnect

from app.api.deps import get_devices, get_devices_ws, get_manager_ws
from app.core.logging import get_logger
from app.schemas.devices import DeviceReadiness, DeviceReadinessMessage
from app.services.device_readiness import DeviceReadinessService
from app.services.hardware_manager import HardwareManager

log = get_logger("api.devices")

router = APIRouter(prefix="/api/devices", tags=["devices"])
ws_router = APIRouter()


@router.get("/readiness", response_model=DeviceReadiness, summary="Central device readiness snapshot")
async def device_readiness(service: DeviceReadinessService = Depends(get_devices)) -> DeviceReadiness:
    return await service.snapshot()


@router.post("/refresh", response_model=DeviceReadiness, summary="Run genuine device checks now")
async def refresh_devices(service: DeviceReadinessService = Depends(get_devices)) -> DeviceReadiness:
    return await service.refresh()


@ws_router.websocket("/ws/devices")
async def devices_socket(
    websocket: WebSocket,
    service: DeviceReadinessService = Depends(get_devices_ws),
    manager: HardwareManager = Depends(get_manager_ws),
) -> None:
    origin = websocket.headers.get("origin")
    if origin is not None and origin.rstrip("/") not in manager.settings.cors_origins:
        await websocket.close(code=1008, reason="origin not allowed")
        return
    await websocket.accept()

    async def send_updates() -> None:
        last_json = ""
        while True:
            readiness = await service.snapshot()
            message = DeviceReadinessMessage(readiness=readiness).model_dump_json()
            if message != last_json:
                await websocket.send_text(message)
                last_json = message
            await asyncio.sleep(1.0)

    async def watch_disconnect() -> None:
        while True:
            await websocket.receive_text()

    tasks = {asyncio.create_task(send_updates()), asyncio.create_task(watch_disconnect())}
    try:
        done, _ = await asyncio.wait(tasks, return_when=asyncio.FIRST_COMPLETED)
        for task in done:
            exc = task.exception()
            if exc is not None and not isinstance(exc, (WebSocketDisconnect, RuntimeError)):
                log.error("device readiness websocket failed", extra={"error": repr(exc)})
    finally:
        for task in tasks:
            task.cancel()
        await asyncio.gather(*tasks, return_exceptions=True)
