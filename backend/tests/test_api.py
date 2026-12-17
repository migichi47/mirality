import pytest
from fastapi.testclient import TestClient
from starlette.websockets import WebSocketDisconnect

from app import __version__
from app.core.config import load_settings
from app.hardware.mock_provider import MockHardwareProvider
from app.hardware.openarm_provider import OpenArmHardwareProvider
from app.main import create_app
from tests.conftest import FakeRunner

ORIGIN = {"origin": "http://localhost:3000"}


@pytest.fixture
def client(sim_settings):
    with TestClient(create_app(sim_settings)) as client:
        yield client


def wait_for_cycle(client: TestClient) -> dict:
    """The first monitoring cycle runs right after startup; the WebSocket reports it."""
    with client.websocket_connect("/ws/hardware", headers=ORIGIN) as ws:
        while True:
            message = ws.receive_json()
            if message["status"]["cycle"] > 0:
                return message


def test_startup_and_health(client):
    response = client.get("/api/health")
    assert response.status_code == 200
    body = response.json()
    assert body["status"] == "ok"
    assert body["service"] == "mirality-core"
    assert body["version"] == __version__
    assert body["mode"] == "simulation"
    assert body["simulated"] is True
    assert body["uptime_s"] >= 0


def test_hardware_status_contract(client):
    wait_for_cycle(client)
    body = client.get("/api/hardware/status").json()
    assert body["mode"] == "simulation"
    assert body["simulated"] is True
    assert body["provider"] == "mock"
    assert body["robot"] == {
        "name": "OpenArm 2.0",
        "type": "pedestal",
        "connection": "connected",
        "can_interface": "can0",
        "motors": {"expected": 8, "detected": 8, "responding_count": 8, "responding": True, "missing_ids": []},
        "calibrated": False,
        "enabled": False,
        "operational": "idle",
        "calibration_state": "uncalibrated",
    }
    assert body["leader"] == {"type": "ker", "connected": True, "streaming": True}
    assert body["cameras"] == {"right": True, "left": True}
    assert body["updated_at"] is not None


def test_hardware_diagnostics(client):
    wait_for_cycle(client)
    body = client.get("/api/hardware/diagnostics").json()
    assert [check["id"] for check in body["checks"]] == [
        "backend", "can_adapter", "can_interface", "can_state", "motor_discovery",
        "motor_communication", "leader_device", "leader_streaming", "camera_right", "camera_left",
    ]
    for check in body["checks"]:
        assert check["status"] == "pass"
        assert check["simulated"] is True
        assert check["checked_at"] and check["last_success_at"]
    assert [motor["joint"] for motor in body["motors"]] == [
        "J1", "J2", "J3", "J4", "J5", "J6", "J7", "J8 (gripper)",
    ]
    assert body["robot_connection"] == "connected"


def test_hardware_config(client):
    body = client.get("/api/hardware/config").json()
    assert body == {
        "mode": "simulation",
        "simulated": True,
        "provider": "mock",
        "robot_name": "OpenArm 2.0",
        "robot_type": "pedestal",
        "leader_type": "ker",
        "can_interface": "can0",
        "expected_motor_ids": [1, 2, 3, 4, 5, 6, 7, 8],
        "check_interval_s": 0.2,
        "probe_interval_s": 60.0,
        "active_probes": True,
        "camera_devices": {"right": "/dev/camera_wrist_right", "left": "/dev/camera_wrist_left"},
        "sim_scenario": "healthy",
        "telemetry_hz": 10.0,
    }


def test_partial_and_disconnected_over_the_api(sim_settings):
    provider = MockHardwareProvider(sim_settings, "partial")
    with TestClient(create_app(sim_settings, provider=provider)) as client:
        body = client.post("/api/hardware/refresh").json()
        assert body["robot_connection"] == "partial"
        status = client.get("/api/hardware/status").json()
        assert status["robot"]["connection"] == "partial"
        assert status["robot"]["motors"]["missing_ids"] == [8]
        assert status["cameras"] == {"right": True, "left": False}

        provider.set_scenario("disconnected")
        client.post("/api/hardware/refresh")
        status = client.get("/api/hardware/status").json()
        assert status["robot"]["connection"] == "disconnected"
        assert status["leader"] == {"type": "ker", "connected": False, "streaming": False}
        assert status["simulated"] is True


def test_websocket_pushes_status_updates(sim_settings):
    provider = MockHardwareProvider(sim_settings)
    with TestClient(create_app(sim_settings, provider=provider)) as client:
        with client.websocket_connect("/ws/hardware", headers=ORIGIN) as ws:
            first = ws.receive_json()
            assert first["type"] == "hardware_snapshot"
            assert first["status"]["simulated"] is True
            assert len(first["diagnostics"]["checks"]) == 10

            while first["status"]["robot"]["connection"] != "connected":
                first = ws.receive_json()

            provider.set_scenario("disconnected")
            update = ws.receive_json()
            while update["status"]["robot"]["connection"] != "disconnected":
                update = ws.receive_json()
            assert update["status"]["cycle"] > first["status"]["cycle"]
            assert update["diagnostics"]["robot_connection"] == "disconnected"


def test_websocket_clients_share_one_monitoring_loop(sim_settings):
    calls = 0

    class CountingProvider(MockHardwareProvider):
        async def check_can_adapter(self):
            nonlocal calls
            calls += 1
            return await super().check_can_adapter()

    with TestClient(create_app(sim_settings, provider=CountingProvider(sim_settings))) as client:
        with (
            client.websocket_connect("/ws/hardware", headers=ORIGIN) as a,
            client.websocket_connect("/ws/hardware", headers=ORIGIN) as b,
            client.websocket_connect("/ws/hardware", headers=ORIGIN) as c,
        ):
            cycles = set()
            for _ in range(4):
                versions = {ws.receive_json()["status"]["cycle"] for ws in (a, b, c)}
                cycles |= versions
            newest = max(cycles)
        # one provider call per cycle, no matter how many clients are attached
        assert calls <= newest + 2


def test_websocket_rejects_foreign_origins(client):
    with pytest.raises(WebSocketDisconnect) as excinfo:
        with client.websocket_connect("/ws/hardware", headers={"origin": "https://evil.example"}) as ws:
            ws.receive_json()
    assert excinfo.value.code == 1008


def test_cors_allows_the_dashboard_origin_only(client):
    allowed = client.get("/api/health", headers=ORIGIN)
    assert allowed.headers["access-control-allow-origin"] == "http://localhost:3000"
    denied = client.get("/api/health", headers={"origin": "https://evil.example"})
    assert "access-control-allow-origin" not in denied.headers


def test_hardware_mode_reports_real_errors_instead_of_simulating(hw_settings, tmp_path):
    provider = OpenArmHardwareProvider(
        hw_settings, FakeRunner(), sysfs_root=tmp_path / "sys", dev_root=tmp_path, platform="linux",
    )
    with TestClient(create_app(hw_settings, provider=provider)) as client:
        health = client.get("/api/health").json()
        assert health["mode"] == "hardware" and health["simulated"] is False

        diagnostics = client.post("/api/hardware/refresh").json()
        status = client.get("/api/hardware/status").json()
        assert status["mode"] == "hardware"
        assert status["simulated"] is False
        assert status["provider"] == "openarm"
        assert status["robot"]["connection"] == "disconnected"
        assert status["robot"]["motors"]["detected"] == 0
        assert status["robot"]["calibrated"] is None and status["robot"]["enabled"] is None
        failed = {c["id"]: c for c in diagnostics["checks"] if c["status"] == "fail"}
        assert {"can_adapter", "can_interface", "leader_device", "camera_right", "camera_left"} <= set(failed)
        assert failed["can_interface"]["error"]
        assert client.get("/api/hardware/config").json()["sim_scenario"] is None


def test_default_hardware_mode_app_uses_the_real_provider():
    app = create_app(load_settings({"MIRALITY_MODE": "hardware"}))
    assert isinstance(app.state.hardware.provider, OpenArmHardwareProvider)


def test_no_endpoint_can_start_processes_or_command_the_robot(client):
    """The only mutating surface is read-only refresh + simulation-only endpoints.

    The /api/simulation/* endpoints answer 409 outside MIRALITY_MODE=mujoco
    (covered by the isolation tests) and only ever command the virtual model.
    """
    paths = client.get("/openapi.json").json()["paths"]
    mutating = {(method, path) for path, ops in paths.items() for method in ops if method != "get"}
    assert mutating == {
        ("post", "/api/hardware/refresh"),
        ("post", "/api/simulation/command"),
        ("post", "/api/simulation/targets"),
        ("post", "/api/simulation/gripper"),
        ("post", "/api/simulation/action"),
        # KER device management: read-only detection, the documented
        # read-only ping, and the managed encoder stream process.
        ("post", "/api/ker/detect"),
        ("post", "/api/ker/ping"),
        ("post", "/api/ker/stream/start"),
        ("post", "/api/ker/stream/stop"),
        # Device checks remain read-only; camera discovery opens no stream.
        ("post", "/api/devices/refresh"),
        ("post", "/api/cameras/refresh"),
        # Mode switching swaps the telemetry provider but never commands motors.
        ("post", "/api/control/mode"),
        ("post", "/api/control/teleoperation/start"),
        ("post", "/api/control/teleoperation/stop"),
        # Recording sessions save demonstrations; they cannot command motors.
        ("post", "/api/recording/root"),
        ("post", "/api/recording/browse"),
        ("post", "/api/recording/sessions"),
        ("post", "/api/recording/sessions/{session_id}/validate"),
        ("post", "/api/recording/sessions/{session_id}/start"),
        ("post", "/api/recording/sessions/{session_id}/stop"),
    }
    assert client.get("/api/processes").json() == {"processes": []}
