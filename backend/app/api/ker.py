"""KER leader-device API + WebSocket.

All state comes from KERService, which only reports what it observed on this
machine. The only KER commands ever launched are the documented read-only
``openarm-ker-cli ping`` and ``openarm-ker-cli stream``.
"""

import asyncio

from fastapi import APIRouter, Depends, HTTPException, WebSocket, WebSocketDisconnect

from app.api.deps import get_ker, get_ker_ws
from app.core.logging import get_logger
from app.ker.service import KERService, KerBusy, KerError, KerPreconditionFailed, KerStreamCrashed
from app.schemas.ker import KerDiagnostics, KerPingResult, KerSnapshotMessage, KerStatus, KerStreamStatus

log = get_logger("api.ker")

router = APIRouter(prefix="/api/ker", tags=["ker"])
ws_router = APIRouter()


@router.get("/status", response_model=KerStatus, summary="Current known KER state (no new device commands)")
async def ker_status(ker: KERService = Depends(get_ker)) -> KerStatus:
    return ker.snapshot()


@router.get(
    "/diagnostics",
    response_model=KerDiagnostics,
    summary="Dependency, USB, permission and CLI checks (read-only)",
)
async def ker_diagnostics(ker: KERService = Depends(get_ker)) -> KerDiagnostics:
    return await ker.diagnostics()


@router.post("/detect", response_model=KerStatus, summary="Run USB detection now (sysfs + lsusb)")
async def ker_detect(ker: KERService = Depends(get_ker)) -> KerStatus:
    return await ker.detect()


@router.post(
    "/ping",
    response_model=KerPingResult,
    summary="Run `openarm-ker-cli ping` and report the real result",
    responses={409: {"description": "the managed stream is holding the device"}},
)
async def ker_ping(ker: KERService = Depends(get_ker)) -> KerPingResult:
    try:
        return await ker.ping()
    except KerBusy as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc


@router.post(
    "/stream/start",
    response_model=KerStreamStatus,
    summary="Start the managed encoder stream (one process only)",
    responses={
        409: {"description": "a stream is already running"},
        503: {"description": "prerequisites not met or the process exited immediately"},
    },
)
async def ker_stream_start(ker: KERService = Depends(get_ker)) -> KerStreamStatus:
    try:
        return await ker.start_stream()
    except KerBusy as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc
    except (KerPreconditionFailed, KerStreamCrashed) as exc:
        raise HTTPException(status_code=503, detail=str(exc)) from exc
    except KerError as exc:
        raise HTTPException(status_code=500, detail=str(exc)) from exc


@router.post(
    "/stream/stop",
    response_model=KerStreamStatus,
    summary="Stop the managed encoder stream cleanly",
    responses={409: {"description": "no stream is running"}},
)
async def ker_stream_stop(ker: KERService = Depends(get_ker)) -> KerStreamStatus:
    try:
        return await ker.stop_stream()
    except KerBusy as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc


@ws_router.websocket("/ws/ker")
async def ker_socket(websocket: WebSocket, ker: KERService = Depends(get_ker_ws)) -> None:
    origin = websocket.headers.get("origin")
    if origin is not None and origin.rstrip("/") not in ker.settings.cors_origins:
        await websocket.close(code=1008, reason="origin not allowed")
        return
    await websocket.accept()

    async def send_updates() -> None:
        version = ker.version
        await websocket.send_text(KerSnapshotMessage(status=ker.snapshot()).model_dump_json())
        while True:
            status = await ker.wait_for_update(version)
            version = ker.version
            await websocket.send_text(KerSnapshotMessage(status=status).model_dump_json())

    async def watch_disconnect() -> None:
        while True:
            await websocket.receive_text()

    tasks = {asyncio.create_task(send_updates()), asyncio.create_task(watch_disconnect())}
    try:
        done, _ = await asyncio.wait(tasks, return_when=asyncio.FIRST_COMPLETED)
        for task in done:
            exc = task.exception()
            if exc is not None and not isinstance(exc, (WebSocketDisconnect, RuntimeError)):
                log.error("KER websocket failed", extra={"error": repr(exc)})
    finally:
        for task in tasks:
            task.cancel()
        await asyncio.gather(*tasks, return_exceptions=True)
