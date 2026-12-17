"""LeRobot recording session API."""

from fastapi import APIRouter, Depends, HTTPException

from app.api.deps import get_recording
from app.schemas.recording import (
    RecordingCreateRequest,
    RecordingDevicesResponse,
    RecordingDirectoryCreateRequest,
    RecordingDirectoryListing,
    RecordingHistoryResponse,
    RecordingRootStatus,
    RecordingRootUpdateRequest,
    RecordingSession,
    RecordingSessionsResponse,
    RecordingValidation,
)
from app.recording.service import RecordingService

router = APIRouter(prefix="/api/recording", tags=["recording"])


@router.get("/devices", response_model=RecordingDevicesResponse, summary="Discovered recording devices")
async def recording_devices(service: RecordingService = Depends(get_recording)) -> RecordingDevicesResponse:
    robots, cameras = await service.devices()
    available, error = service.backend_status()
    return RecordingDevicesResponse(
        robots=robots,
        cameras=cameras,
        recording_backend_available=available,
        recording_backend_error=error,
        dataset_root=str(service.root),
        default_fps=service.settings.recording_fps,
    )


@router.get("/root", response_model=RecordingRootStatus, summary="Local recording save location")
async def recording_root(service: RecordingService = Depends(get_recording)) -> RecordingRootStatus:
    return service.root_status()


@router.post("/root", response_model=RecordingRootStatus, summary="Change the local recording save location")
async def update_recording_root(
    request: RecordingRootUpdateRequest,
    service: RecordingService = Depends(get_recording),
) -> RecordingRootStatus:
    try:
        return await service.set_root(request.path, persist=request.persist)
    except RuntimeError as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc


@router.get("/browse", response_model=RecordingDirectoryListing, summary="Browse directories for a save location")
async def browse_recording_directories(
    path: str | None = None,
    service: RecordingService = Depends(get_recording),
) -> RecordingDirectoryListing:
    try:
        return service.browse(path)
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc


@router.post("/browse", response_model=RecordingDirectoryListing, summary="Create a folder while browsing")
async def create_recording_directory(
    request: RecordingDirectoryCreateRequest,
    service: RecordingService = Depends(get_recording),
) -> RecordingDirectoryListing:
    try:
        return service.create_directory(request.path, request.name)
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc


@router.get("/sessions", response_model=RecordingSessionsResponse, summary="Recording sessions")
async def sessions(service: RecordingService = Depends(get_recording)) -> RecordingSessionsResponse:
    return RecordingSessionsResponse(sessions=service.sessions())


@router.post("/sessions", response_model=RecordingSession, status_code=201, summary="Create a recording session")
async def create_session(
    request: RecordingCreateRequest,
    service: RecordingService = Depends(get_recording),
) -> RecordingSession:
    try:
        return await service.create(request)
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc


@router.get("/sessions/{session_id}", response_model=RecordingSession, summary="Recording session status")
async def session(session_id: str, service: RecordingService = Depends(get_recording)) -> RecordingSession:
    try:
        return service.session(session_id)
    except KeyError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc


@router.post("/sessions/{session_id}/validate", response_model=RecordingValidation, summary="Validate recording prerequisites")
async def validate_session(session_id: str, service: RecordingService = Depends(get_recording)) -> RecordingValidation:
    try:
        return await service.validate(session_id)
    except KeyError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc


@router.post("/sessions/{session_id}/start", response_model=RecordingSession, summary="Start synchronized recording")
async def start_session(session_id: str, service: RecordingService = Depends(get_recording)) -> RecordingSession:
    try:
        return await service.start(session_id)
    except KeyError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except RuntimeError as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc


@router.post("/sessions/{session_id}/stop", response_model=RecordingSession, summary="Stop and finalize an episode")
async def stop_session(session_id: str, service: RecordingService = Depends(get_recording)) -> RecordingSession:
    try:
        return await service.stop(session_id)
    except KeyError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc


@router.get("/history", response_model=RecordingHistoryResponse, summary="Saved LeRobot datasets")
async def history(service: RecordingService = Depends(get_recording)) -> RecordingHistoryResponse:
    return RecordingHistoryResponse(datasets=service.history())
