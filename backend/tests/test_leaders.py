"""Leader-manager, phone pairing and phone-protocol tests.

These never touch real hardware or MuJoCo: a stub SimulationCapable stands in
for the physics engine and records what the phone session asks it to do.
"""

import contextlib
import json
import time
from datetime import datetime, timedelta, timezone

import pytest
from fastapi.testclient import TestClient
from starlette.websockets import WebSocketDisconnect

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
from app.leaders.phone.pairing import PairingError, PairingService
from app.leaders.phone.schemas import PROTOCOL_VERSION
from app.main import create_app
from app.schemas.common import CheckStatus
from app.schemas.robot import SimCommandAction, SimEngineState, SimulationStatus


class StubSimProvider(HardwareProvider, SimulationCapable):
    """Minimal simulated provider — records commands instead of stepping physics."""

    name = "stub-sim"
    simulated = True
    probes_are_cheap = True
    requires_can_bus = False

    def __init__(self) -> None:
        self.targets: list[float] | None = None
        self.joints: dict[int, float] = {}
        self.gripper: dict | None = None
        self.actions: list[str] = []
        self.commands: list[str] = []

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
        self.commands.append(action.value)
        return self._status()

    async def sim_set_targets(self, targets: list[float]) -> SimulationStatus:
        self.targets = list(targets)
        return self._status()

    async def sim_set_joint(self, index: int, position: float) -> SimulationStatus:
        self.joints[index] = position
        return self._status()

    async def sim_set_gripper(self, position=None, action=None) -> SimulationStatus:
        self.gripper = {"position": position, "action": action}
        return self._status()

    async def sim_apply_action(self, name: str) -> SimulationStatus:
        self.actions.append(name)
        return self._status()


@pytest.fixture
def settings(tmp_path):
    return load_settings(
        {
            "MIRALITY_MODE": "mujoco",
            "HARDWARE_CHECK_INTERVAL": "0.2",
            "MIRALITY_LEADER_STORE": str(tmp_path / "leaders.json"),
        }
    )


@pytest.fixture
def stub() -> StubSimProvider:
    return StubSimProvider()


def _envelope(**fields):
    return {"protocolVersion": PROTOCOL_VERSION, "sequence": 1, "timestamp": 0, **fields}


def _manager_with(provider):
    from app.services.hardware_manager import HardwareManager

    settings = load_settings({"MIRALITY_MODE": "mujoco", "HARDWARE_CHECK_INTERVAL": "0.2"})
    return HardwareManager(settings, provider=provider)


# -- routing ------------------------------------------------------------------


def test_routing_allows_phone_to_mujoco(settings, stub):
    manager = LeaderManager(settings, _manager_with(stub))
    assert manager.resolve_target(LeaderKind.PHONE, "mujoco") is stub
    assert manager.resolve_target(LeaderKind.PHONE, "sim") is stub


def test_routing_rejects_physical(settings, stub):
    manager = LeaderManager(settings, _manager_with(stub))
    for name in ("physical", "openarm", "hardware"):
        with pytest.raises(RoutingError, match="only target the MuJoCo"):
            manager.resolve_target(LeaderKind.PHONE, name)


def test_routing_rejects_unknown(settings, stub):
    manager = LeaderManager(settings, _manager_with(stub))
    with pytest.raises(RoutingError, match="unknown robot target"):
        manager.resolve_target(LeaderKind.PHONE, "the-moon")


def test_routing_rejects_when_no_sim(tmp_path):
    settings = load_settings(
        {"MIRALITY_MODE": "simulation", "MIRALITY_LEADER_STORE": str(tmp_path / "s.json")}
    )
    from app.services.hardware_manager import HardwareManager

    manager = LeaderManager(settings, HardwareManager(settings))
    with pytest.raises(RoutingError, match="no simulation is active"):
        manager.resolve_target(LeaderKind.PHONE, "mujoco")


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


# -- pairing ---------------------------------------------------------------------


def _pairing(tmp_path, **env) -> PairingService:
    base = {"MIRALITY_MODE": "mujoco", "MIRALITY_LEADER_STORE": str(tmp_path / "s.json")}
    return PairingService(load_settings({**base, **env}))


def test_pairing_offer_and_redeem(tmp_path):
    svc = _pairing(tmp_path)
    offer = svc.create_offer()
    assert len(offer.code.replace("-", "")) == 8
    leader, token = svc.redeem(offer.code, "test-phone")
    assert token.startswith("mlp_")
    assert svc.authenticate(token).id == leader.id


def test_pairing_code_is_single_use(tmp_path):
    svc = _pairing(tmp_path)
    offer = svc.create_offer()
    svc.redeem(offer.code, None)
    with pytest.raises(PairingError, match="unknown pairing code"):
        svc.redeem(offer.code, None)


def test_pairing_code_expires(tmp_path):
    svc = _pairing(tmp_path, MIRALITY_PAIRING_TTL_S="10")
    offer = svc.create_offer()
    offer.expires_at = datetime.now(timezone.utc) - timedelta(seconds=1)
    with pytest.raises(PairingError, match="expired"):
        svc.redeem(offer.code, None)


def test_pairing_unknown_code(tmp_path):
    svc = _pairing(tmp_path)
    with pytest.raises(PairingError) as err:
        svc.redeem("AAAA-BBBB", None)
    assert err.value.code == "invalid_code"


def test_pairing_rate_limit(tmp_path):
    svc = _pairing(tmp_path, MIRALITY_PAIRING_RATE_PER_MINUTE="3")
    for _ in range(3):
        with pytest.raises(PairingError):
            svc.redeem("AAAA-BBBB", None)
    with pytest.raises(PairingError) as err:
        svc.redeem("AAAA-BBBB", None)
    assert err.value.code == "rate_limited"


def test_token_hash_persists_across_restart(tmp_path):
    svc = _pairing(tmp_path)
    _, token = svc.redeem(svc.create_offer().code, "p")
    svc2 = _pairing(tmp_path)  # new instance, same store file
    assert svc2.authenticate(token) is not None
    # the raw token is never persisted
    assert token not in (tmp_path / "s.json").read_text()


def test_revoked_token_is_rejected(tmp_path):
    svc = _pairing(tmp_path)
    leader, token = svc.redeem(svc.create_offer().code, "p")
    assert svc.revoke(leader.id)
    with pytest.raises(PairingError) as err:
        svc.authenticate(token)
    assert err.value.code == "revoked"


def test_expired_session_is_rejected(tmp_path):
    svc = _pairing(tmp_path, MIRALITY_PHONE_SESSION_TTL_S="60")
    leader, token = svc.redeem(svc.create_offer().code, "p")
    leader.expires_at = datetime.now(timezone.utc) - timedelta(seconds=1)
    with pytest.raises(PairingError) as err:
        svc.authenticate(token)
    assert err.value.code == "session_expired"


# -- API + websocket ------------------------------------------------------------


@pytest.fixture
def client(settings, stub):
    with TestClient(create_app(settings, provider=stub)) as client:
        yield client


def _pair(client) -> tuple[str, str]:
    offer = client.post("/api/leaders/phone/offers").json()
    res = client.post("/api/leaders/phone/pair", json={"code": offer["code"], "device_name": "t"})
    assert res.status_code == 200, res.text
    body = res.json()
    return body["leader_id"], body["token"]


def _recv_type(ws, wanted: str, limit: int = 50) -> dict:
    """Read messages until one of ``wanted`` type arrives (telemetry interleaves)."""
    for _ in range(limit):
        message = json.loads(ws.receive_text())
        if message.get("type") == wanted:
            return message
    raise AssertionError(f"no {wanted!r} message within {limit} reads")


@contextlib.contextmanager
def _connect(client):
    _, token = _pair(client)
    with client.websocket_connect("/ws/phone-leader") as ws:
        ws.send_text(json.dumps(_envelope(type="hello", token=token, target="mujoco", device_name="t")))
        yield ws


def test_offer_endpoint(client):
    res = client.post("/api/leaders/phone/offers")
    assert res.status_code == 200
    body = res.json()
    assert body["code"] and "-" in body["code"]
    payload = json.loads(body["pairing_payload"])
    assert payload["code"] == body["code"]


def test_pair_endpoint_rejects_bad_code(client):
    res = client.post("/api/leaders/phone/pair", json={"code": "NOPE-0000"})
    assert res.status_code == 403


def test_list_leaders_includes_ker(client):
    res = client.get("/api/leaders")
    assert res.status_code == 200
    kinds = {leader["kind"] for leader in res.json()["leaders"]}
    assert "ker" in kinds


def test_revoke_endpoint(client):
    leader_id, _ = _pair(client)
    res = client.delete(f"/api/leaders/phone/{leader_id}")
    assert res.status_code == 200
    assert client.delete(f"/api/leaders/phone/{leader_id}").status_code == 404


def test_network_addresses_endpoint(client):
    res = client.get("/api/leaders/network/addresses")
    assert res.status_code == 200
    assert "candidates" in res.json()


def test_ws_requires_hello_first(client):
    with client.websocket_connect("/ws/phone-leader") as ws:
        ws.send_text(json.dumps(_envelope(type="stop", target="mujoco")))
        with pytest.raises(WebSocketDisconnect):
            ws.receive_text()


def test_ws_rejects_bad_token(client):
    with client.websocket_connect("/ws/phone-leader") as ws:
        ws.send_text(json.dumps(_envelope(type="hello", token="mlp_wrong", target="mujoco")))
        with pytest.raises(WebSocketDisconnect):
            ws.receive_text()


def test_ws_hello_welcome_and_commands(client, stub):
    with _connect(client) as ws:
        welcome = _recv_type(ws, "welcome")
        assert welcome["owns_target"] is True

        ws.send_text(json.dumps(_envelope(type="joint_target", joint="J3", position=0.5)))
        reply = _recv_type(ws, "ack")
        assert reply["applied"] == "joint_target"
        assert stub.joints == {3: 0.5}

        ws.send_text(json.dumps(_envelope(type="joint_targets", targets=[0.1] * 8)))
        _recv_type(ws, "ack")
        assert stub.targets == [0.1] * 8

        ws.send_text(json.dumps(_envelope(type="gripper", action="open")))
        _recv_type(ws, "ack")
        assert stub.gripper == {"position": None, "action": "open"}

        ws.send_text(json.dumps(_envelope(type="sim_command", action="reset")))
        _recv_type(ws, "ack")
        assert "reset" in stub.commands

        ws.send_text(json.dumps(_envelope(type="stop")))
        _recv_type(ws, "ack")
        assert "stop" in stub.commands

        ws.send_text(json.dumps(_envelope(type="ping")))
        assert _recv_type(ws, "pong")["type"] == "pong"


def test_ws_streams_telemetry(client):
    with _connect(client) as ws:
        frame = _recv_type(ws, "robot_telemetry")
        assert frame["telemetry"]["source"] in ("simulated", "unavailable")


def test_ws_rejects_physical_target_command(client):
    with _connect(client) as ws:
        _recv_type(ws, "welcome")
        ws.send_text(json.dumps(_envelope(type="sim_command", target="physical", action="stop")))
        reply = _recv_type(ws, "error")
        assert reply["code"] == "target_unavailable"


def test_ws_second_phone_is_observer(client):
    _, token1 = _pair(client)
    _, token2 = _pair(client)
    with client.websocket_connect("/ws/phone-leader") as ws1:
        ws1.send_text(json.dumps(_envelope(type="hello", token=token1, target="mujoco")))
        assert _recv_type(ws1, "welcome")["owns_target"] is True
        with client.websocket_connect("/ws/phone-leader") as ws2:
            ws2.send_text(json.dumps(_envelope(type="hello", token=token2, target="mujoco")))
            _recv_type(ws2, "welcome")
            state = _recv_type(ws2, "leader_state")
            assert state["owns_target"] is False
            ws2.send_text(json.dumps(_envelope(type="stop", target="mujoco")))
            reply = _recv_type(ws2, "error")
            assert reply["code"] == "not_target_owner"


def test_disconnect_holds_position(client, stub):
    with _connect(client) as ws:
        _recv_type(ws, "welcome")
    deadline = time.monotonic() + 3
    while "stop" not in stub.commands and time.monotonic() < deadline:
        time.sleep(0.05)
    assert "stop" in stub.commands
