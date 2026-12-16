"""Camera inventory and preview APIs."""

import asyncio
import base64

from fastapi import APIRouter, Depends, HTTPException, Response, WebSocket, WebSocketDisconnect
from fastapi.responses import StreamingResponse

from app.api.deps import get_cameras, get_cameras_ws, get_manager_ws
from app.cameras.service import CameraService
from app.core.logging import get_logger
from app.schemas.cameras import CameraPreview, CameraSnapshot
from app.services.hardware_manager import HardwareManager

log = get_logger("api.cameras")

router = APIRouter(prefix="/api/cameras", tags=["cameras"])
ws_router = APIRouter()


@router.get("", response_model=CameraSnapshot, summary="Discovered camera inventory")
async def camera_inventory(service: CameraService = Depends(get_cameras)) -> CameraSnapshot:
    return await service.refresh_if_due()


@router.post("/refresh", response_model=CameraSnapshot, summary="Run camera discovery now")
async def refresh_cameras(service: CameraService = Depends(get_cameras)) -> CameraSnapshot:
    return await service.discover()


async def _frame(camera_id: str, service: CameraService):
    try:
        device = await service.start_stream(camera_id)
        frame = service.latest_frame(camera_id)
        if frame is None:
            frame = await service.wait_for_frame(camera_id, timeout_s=3.0)
        return device, frame
    except Exception as exc:
        try:
            detail = service.get(camera_id).error or str(exc)
        except Exception:
            detail = str(exc)
        raise HTTPException(status_code=404, detail=detail) from exc


@router.get("/{camera_id}/preview", response_model=CameraPreview, summary="Latest camera frame as a data URL")
async def camera_preview(camera_id: str, service: CameraService = Depends(get_cameras)) -> CameraPreview:
    _, frame = await _frame(camera_id, service)
    jpeg = CameraService._jpeg(frame)
    return CameraPreview(
        camera_id=camera_id,
        mime_type="image/jpeg",
        data_url=f"data:image/jpeg;base64,{base64.b64encode(jpeg).decode('ascii')}",
        captured_at=frame.captured_at,
        width=frame.width,
        height=frame.height,
        sequence=frame.sequence,
    )


@router.get("/{camera_id}/preview.jpg", include_in_schema=False)
async def camera_preview_jpeg(camera_id: str, service: CameraService = Depends(get_cameras)) -> Response:
    _, frame = await _frame(camera_id, service)
    return Response(content=CameraService._jpeg(frame), media_type="image/jpeg")


@router.get("/{camera_id}/preview.mjpeg", include_in_schema=False)
async def camera_preview_mjpeg(camera_id: str, service: CameraService = Depends(get_cameras)) -> StreamingResponse:
    await service.start_stream(camera_id)
    return StreamingResponse(
        service.mjpeg_frames(camera_id),
        media_type="multipart/x-mixed-replace; boundary=mirality",
    )


@ws_router.websocket("/ws/cameras")
async def cameras_socket(
    websocket: WebSocket,
    service: CameraService = Depends(get_cameras_ws),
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
            snapshot = await service.refresh_if_due()
            payload = snapshot.model_dump_json()
            if payload != last_json:
                await websocket.send_text(payload)
                last_json = payload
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
                log.error("camera websocket failed", extra={"error": repr(exc)})
    finally:
        for task in tasks:
            task.cancel()
        await asyncio.gather(*tasks, return_exceptions=True)
