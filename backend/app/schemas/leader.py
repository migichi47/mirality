"""Leader-device management schemas."""

from pydantic import BaseModel

from app.leaders.base import LeaderInfo


class LeaderListResponse(BaseModel):
    leaders: list[LeaderInfo]
