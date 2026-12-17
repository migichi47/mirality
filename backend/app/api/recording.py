"""LeRobot recording session API."""

from fastapi import APIRouter, Depends, HTTPException
from fastapi.responses import FileResponse

from app.api.deps import get_recording
from app.schemas.recording import (
    RecordingCreateRequest,
    RecordingDevicesResponse,
    RecordingHistoryResponse,
    RecordingLibraryResponse,
    RecordingRootStatus,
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


@router.get("/root", response_model=RecordingRootStatus, summary="Fixed local recording folder")
async def recording_root(service: RecordingService = Depends(get_recording)) -> RecordingRootStatus:
    return service.root_status()


@router.get("/library", response_model=RecordingLibraryResponse, summary="Recorded datasets, episodes and videos")
async def recording_library(service: RecordingService = Depends(get_recording)) -> RecordingLibraryResponse:
    return service.library()


@router.get("/library/video/{dataset}/{video_key}/{episode}", summary="Stream one recorded episode video")
async def library_video(
    dataset: str,
    video_key: str,
    episode: str,
    service: RecordingService = Depends(get_recording),
) -> FileResponse:
    try:
        path = service.library_video_path(dataset, video_key, episode)
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    except KeyError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    return FileResponse(path, media_type="video/mp4", filename=path.name)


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
