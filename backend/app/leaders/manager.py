"""Leader manager: provider registry, leader→target routing, ownership.

The routing table is deliberately tiny: leaders may only command targets they
are explicitly allowed to reach. Today the only permitted route is

    phone → mujoco

Requesting a physical target (``openarm``, ``hardware``, ``physical``) is
rejected with an informative error — leader commands can never reach CAN,
SocketCAN or the OpenArm motor controllers through this layer.

Ownership is exclusive: at most one leader owns a target at a time. A second
leader that connects while the target is taken becomes an observer — it
receives telemetry but its commands are rejected until it successfully
``claim``s the target (after the owner releases or disconnects).
"""

import asyncio
from enum import StrEnum

from app.core.config import Settings
from app.core.logging import get_logger
from app.hardware.base import SimulationCapable
from app.leaders.base import LeaderInfo, LeaderKind, LeaderProvider
from app.services.hardware_manager import HardwareManager

log = get_logger("leaders")

TARGET_MUJOCO = "mujoco"
TARGET_PHYSICAL = "physical"

# Names a leader may put in the ``target`` field, normalized to a target id.
_TARGET_ALIASES = {
    "mujoco": TARGET_MUJOCO,
    "sim": TARGET_MUJOCO,
    "simulation": TARGET_MUJOCO,
    "openarm": TARGET_PHYSICAL,
    "physical": TARGET_PHYSICAL,
    "hardware": TARGET_PHYSICAL,
    "robot": TARGET_PHYSICAL,
}

# The routing table: leader kind → targets it may command.
_ALLOWED_TARGETS: dict[LeaderKind, frozenset[str]] = {
    LeaderKind.PHONE: frozenset({TARGET_MUJOCO}),
    LeaderKind.KER: frozenset({TARGET_MUJOCO, TARGET_PHYSICAL}),
}


class RoutingError(RuntimeError):
    """A leader asked for a target it may not reach, or that is unavailable."""


class OwnershipError(RuntimeError):
    """A leader sent commands for a target it does not own."""


class LeaderManager:
    def __init__(self, settings: Settings, hardware: HardwareManager) -> None:
        self._settings = settings
        self._hardware = hardware
        self._providers: dict[LeaderKind, LeaderProvider] = {}
        self._owners: dict[str, str] = {}  # target -> leader_id
        self._lock = asyncio.Lock()

    @property
    def settings(self) -> Settings:
        return self._settings

    # -- providers --------------------------------------------------------

    def register(self, provider: LeaderProvider) -> None:
        self._providers[provider.kind] = provider
        log.info("leader provider registered", extra={"kind": provider.kind.value})

    def provider(self, kind: LeaderKind) -> LeaderProvider | None:
        return self._providers.get(kind)

    def list_leaders(self) -> list[LeaderInfo]:
        leaders: list[LeaderInfo] = []
        for provider in self._providers.values():
            leaders.extend(provider.leaders())
        for leader in leaders:
            leader.owns_target = self._owners.get(leader.target or "") == leader.id
        return leaders

    def leader(self, leader_id: str) -> LeaderInfo | None:
        for provider in self._providers.values():
            if (info := provider.leader(leader_id)) is not None:
                info.owns_target = self._owners.get(info.target or "") == info.id
                return info
        return None

    # -- routing ------------------------------------------------------------

    @staticmethod
    def normalize_target(name: str) -> str:
        normalized = _TARGET_ALIASES.get(name.strip().lower())
        if normalized is None:
            raise RoutingError(
                f"unknown robot target {name!r}; known targets: mujoco (allowed), physical (rejected)"
            )
        return normalized

    def resolve_target(self, kind: LeaderKind, target: str) -> SimulationCapable:
        """Check the routing table and return the commandable provider."""
        normalized = self.normalize_target(target)
        if normalized == TARGET_PHYSICAL:
            raise RoutingError(
                "physical robot control is not available to leaders in this deployment — "
                "phone commands may only target the MuJoCo simulation"
            )
        if normalized not in _ALLOWED_TARGETS.get(kind, frozenset()):
            raise RoutingError(f"{kind.value} leaders may not command target {normalized!r}")
        provider = self._hardware.provider
        if not isinstance(provider, SimulationCapable):
            raise RoutingError(
                f"no simulation is active (mode={self._settings.mode.value}, "
                f"provider={provider.name}); start the backend with MIRALITY_MODE=mujoco"
            )
        return provider

    # -- ownership ----------------------------------------------------------

    async def claim(self, leader_id: str, target: str) -> bool:
        """Take exclusive ownership of ``target``. False when already owned."""
        async with self._lock:
            owner = self._owners.get(target)
            if owner is not None and owner != leader_id:
                return False
            self._owners[target] = leader_id
            return True

    async def release(self, leader_id: str, target: str | None = None) -> None:
        async with self._lock:
            for name, owner in list(self._owners.items()):
                if owner == leader_id and (target is None or name == target):
                    del self._owners[name]

    def owner(self, target: str) -> str | None:
        return self._owners.get(target)

    def require_owner(self, leader_id: str, target: str) -> None:
        owner = self._owners.get(target)
        if owner != leader_id:
            raise OwnershipError(
                f"leader {leader_id} does not own target {target!r}"
                + (f" (held by {owner})" if owner else " — send a claim first")
            )

    async def disconnect(self, kind: LeaderKind, leader_id: str) -> bool:
        provider = self._providers.get(kind)
        if provider is None:
            return False
        return await provider.disconnect(leader_id)

    async def revoke(self, kind: LeaderKind, leader_id: str) -> bool:
        provider = self._providers.get(kind)
        if provider is None:
            return False
        revoked = await provider.revoke(leader_id)
        await self.release(leader_id)
        return revoked

    async def aclose(self) -> None:
        for provider in self._providers.values():
            await provider.aclose()
