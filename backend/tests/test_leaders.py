"""Leader-manager routing and KER projection tests.

These never touch real hardware or MuJoCo: a stub SimulationCapable stands in
for the physics engine.
"""

import pytest
from fastapi.testclient import TestClient

from app.core.config import load_settings
from app.hardware.base import (
    CheckOutcome,
    HardwareProvider,
    MotorProbe,
    Readiness,
    SimulationCapable,
)
from app.leaders.base import LeaderKind
from app.leaders.manager import (
    TARGET_MUJOCO,
    LeaderManager,
    OwnershipError,
    RoutingError,
)
from app.main import create_app
from app.schemas.common import CheckStatus
from app.schemas.robot import SimCommandAction, SimEngineState, SimulationStatus


class StubSimProvider(HardwareProvider, SimulationCapable):
    """Minimal simulated provider used to satisfy the routing boundary."""

    name = "stub-sim"
    simulated = True
    probes_are_cheap = True
    requires_can_bus = False

    async def check_can_adapter(self) -> CheckOutcome:
        return CheckOutcome(CheckStatus.SKIPPED, "n/a")

    async def check_can_interface(self) -> CheckOutcome:
        return CheckOutcome(CheckStatus.SKIPPED, "n/a")

    async def check_can_state(self) -> CheckOutcome:
        return CheckOutcome(CheckStatus.SKIPPED, "n/a")

    async def probe_motors(self) -> MotorProbe:
        outcome = CheckOutcome.ok("stub motors")
        return MotorProbe(discovery=outcome, communication=outcome)

    async def check_leader_device(self) -> CheckOutcome:
        return CheckOutcome(CheckStatus.SKIPPED, "n/a")

    async def probe_leader_streaming(self) -> CheckOutcome:
        return CheckOutcome(CheckStatus.SKIPPED, "n/a")

    async def check_camera(self, side) -> CheckOutcome:
        return CheckOutcome(CheckStatus.SKIPPED, "n/a")

    async def readiness(self) -> Readiness:
        return Readiness(calibrated=True, enabled=True, operational="ready")

    def _status(self) -> SimulationStatus:
        return SimulationStatus(active=True, state=SimEngineState.RUNNING)

    async def sim_status(self) -> SimulationStatus:
        return self._status()

    async def sim_command(self, action: SimCommandAction) -> SimulationStatus:
        return self._status()

    async def sim_set_targets(self, targets: list[float]) -> SimulationStatus:
        return self._status()

    async def sim_set_joint(self, index: int, position: float) -> SimulationStatus:
        return self._status()

    async def sim_set_gripper(self, position=None, action=None) -> SimulationStatus:
        return self._status()

    async def sim_apply_action(self, name: str) -> SimulationStatus:
        return self._status()


@pytest.fixture
def settings():
    return load_settings({"MIRALITY_MODE": "mujoco", "HARDWARE_CHECK_INTERVAL": "0.2"})


@pytest.fixture
def stub() -> StubSimProvider:
    return StubSimProvider()


def _manager_with(provider):
    from app.services.hardware_manager import HardwareManager

    settings = load_settings({"MIRALITY_MODE": "mujoco", "HARDWARE_CHECK_INTERVAL": "0.2"})
    return HardwareManager(settings, provider=provider)


# -- routing ------------------------------------------------------------------


def test_routing_allows_ker_to_mujoco(settings, stub):
    manager = LeaderManager(settings, _manager_with(stub))
    assert manager.resolve_target(LeaderKind.KER, "mujoco") is stub
    assert manager.resolve_target(LeaderKind.KER, "sim") is stub


def test_routing_rejects_physical(settings, stub):
    manager = LeaderManager(settings, _manager_with(stub))
    for name in ("physical", "openarm", "hardware"):
        with pytest.raises(RoutingError, match="physical robot control is not available"):
            manager.resolve_target(LeaderKind.KER, name)


def test_routing_rejects_unknown(settings, stub):
    manager = LeaderManager(settings, _manager_with(stub))
    with pytest.raises(RoutingError, match="unknown robot target"):
        manager.resolve_target(LeaderKind.KER, "the-moon")


def test_routing_rejects_when_no_sim():
    settings = load_settings({"MIRALITY_MODE": "simulation"})
    from app.services.hardware_manager import HardwareManager

    manager = LeaderManager(settings, HardwareManager(settings))
    with pytest.raises(RoutingError, match="no simulation is active"):
        manager.resolve_target(LeaderKind.KER, "mujoco")


# -- ownership -----------------------------------------------------------------


@pytest.mark.anyio
async def test_exclusive_ownership(settings, stub):
    manager = LeaderManager(settings, _manager_with(stub))
    assert await manager.claim("a", TARGET_MUJOCO)
    assert not await manager.claim("b", TARGET_MUJOCO)
    await manager.release("a")
    assert await manager.claim("b", TARGET_MUJOCO)
    with pytest.raises(OwnershipError):
        manager.require_owner("a", TARGET_MUJOCO)


# -- API -----------------------------------------------------------------------


@pytest.fixture
def client(settings, stub):
    with TestClient(create_app(settings, provider=stub)) as client:
        yield client


def test_list_leaders_contains_only_ker(client):
    res = client.get("/api/leaders")
    assert res.status_code == 200
    leaders = res.json()["leaders"]
    assert {leader["kind"] for leader in leaders} == {"ker"}
    assert leaders[0]["label"] == "KER leader arm"


def test_phone_leader_surface_is_not_registered(client):
    paths = {getattr(route, "path", "") for route in client.app.routes}
    assert "/ws/phone-leader" not in paths
    assert "/api/leaders/network/addresses" not in paths
    assert not any(path.startswith("/api/leaders/phone") for path in paths)
    assert client.post("/api/leaders/phone/offers").status_code == 404
