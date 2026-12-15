import time
from datetime import datetime, timezone

from fastapi import APIRouter, Depends, Request

from app import __version__
from app.api.deps import get_manager
from app.schemas.common import HealthResponse, ProcessListResponse
from app.services.hardware_manager import HardwareManager

router = APIRouter(prefix="/api", tags=["health"])


@router.get("/health", response_model=HealthResponse, summary="Backend availability, version and operating mode")
async def health(request: Request, manager: HardwareManager = Depends(get_manager)) -> HealthResponse:
    return HealthResponse(
        status="ok",
        service="mirality-core",
        version=__version__,
        mode=manager.settings.mode,
        simulated=manager.provider.simulated,
        uptime_s=round(time.monotonic() - request.app.state.started_monotonic, 1),
        time=datetime.now(timezone.utc),
    )


@router.get(
    "/processes",
    response_model=ProcessListResponse,
    summary="External processes supervised by Mirality Core (read-only)",
)
async def processes(manager: HardwareManager = Depends(get_manager)) -> ProcessListResponse:
    return ProcessListResponse(processes=manager.processes.list_processes())
