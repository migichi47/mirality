"""Read-only adapter that lists the KER device alongside phone leaders.

The KER stays fully independent: it is detected, pinged and streamed by
``KERService`` through ``openarm-ker-cli``, and this adapter only projects its
observed state into the common ``LeaderInfo`` shape so the dashboard's leader
list can show it. Nothing here sends traffic to the KER — ``disconnect`` and
``revoke`` are no-ops that report False, because a physical USB device has no
Mirality session to drop or credential to revoke.
"""

from app.core.logging import get_logger
from app.ker.service import KERService
from app.leaders.base import LeaderInfo, LeaderKind, LeaderProvider
from app.schemas.common import ConnectionState
from app.schemas.ker import KerPhase

log = get_logger("leaders.ker")

_CONNECTED_PHASES = {KerPhase.CONNECTED, KerPhase.STREAMING, KerPhase.STREAM_IDLE, KerPhase.STOPPED}


class KerLeaderAdapter(LeaderProvider):
    kind = LeaderKind.KER
    _ID = "ker"

    def __init__(self, ker: KERService) -> None:
        self._ker = ker

    def _info(self) -> LeaderInfo:
        status = self._ker.snapshot()
        connected = status.phase in _CONNECTED_PHASES
        return LeaderInfo(
            id=self._ID,
            kind=LeaderKind.KER,
            label="KER leader arm",
            connection=ConnectionState.CONNECTED if connected else ConnectionState.DISCONNECTED,
            # The KER is the deployment's built-in leader: no Mirality pairing
            # or token is involved, and its stream is its own.
            paired=True,
            authorized=True,
            streaming=status.phase is KerPhase.STREAMING,
            target=None,
            last_seen_at=status.updated_at.isoformat(),
            details={
                "phase": status.phase.value,
                "note": "observed only — KER traffic does not pass through the leader routing layer",
            },
        )

    def leaders(self) -> list[LeaderInfo]:
        return [self._info()]

    def leader(self, leader_id: str) -> LeaderInfo | None:
        return self._info() if leader_id == self._ID else None

    async def disconnect(self, leader_id: str) -> bool:
        return False

    async def revoke(self, leader_id: str) -> bool:
        return False
