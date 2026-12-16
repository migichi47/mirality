"""Common contract every leader provider implements.

A leader provider manages one family of leader devices: their identity,
pairing/authorization state, live connections and disconnect handling. It
never talks to robot hardware — commands are applied by the ``LeaderManager``
through the routing table once the provider has accepted them.
"""

from abc import ABC, abstractmethod
from enum import StrEnum
from typing import Any

from pydantic import BaseModel

from app.schemas.common import ConnectionState


class LeaderKind(StrEnum):
    PHONE = "phone"
    KER = "ker"


class LeaderInfo(BaseModel):
    """One leader device as the dashboard sees it."""

    id: str
    kind: LeaderKind
    label: str
    connection: ConnectionState
    paired: bool
    authorized: bool
    streaming: bool
    # Routing/ownership: which robot target this leader claims (``mujoco``).
    target: str | None = None
    owns_target: bool = False
    paired_at: str | None = None
    last_seen_at: str | None = None
    session_expires_at: str | None = None
    revoked: bool = False
    details: dict[str, Any] = {}


class LeaderProvider(ABC):
    """One family of leader devices (phone PWA, KER, ...)."""

    kind: LeaderKind

    @abstractmethod
    def leaders(self) -> list[LeaderInfo]:
        """Every known leader of this kind, paired or not."""
        ...

    @abstractmethod
    def leader(self, leader_id: str) -> LeaderInfo | None:
        ...

    @abstractmethod
    async def disconnect(self, leader_id: str) -> bool:
        """Drop the live connection of a leader. True when one was open."""
        ...

    @abstractmethod
    async def revoke(self, leader_id: str) -> bool:
        """Invalidate the leader's authorization and drop its connection."""
        ...

    async def aclose(self) -> None:
        """Release provider resources on shutdown (default: nothing)."""
