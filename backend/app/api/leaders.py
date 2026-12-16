"""Leader-device API: list the deployment's known leader devices."""

from fastapi import APIRouter, Depends

from app.api.deps import get_leaders
from app.leaders.manager import LeaderManager
from app.schemas.leader import LeaderListResponse

router = APIRouter(prefix="/api/leaders", tags=["leaders"])


@router.get("", response_model=LeaderListResponse, summary="List known leader devices")
async def list_leaders(leaders: LeaderManager = Depends(get_leaders)) -> LeaderListResponse:
    return LeaderListResponse(leaders=leaders.list_leaders())
