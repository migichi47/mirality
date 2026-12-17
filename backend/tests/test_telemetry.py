"""Robot state + telemetry API and WebSocket tests."""

import time

import pytest
from fastapi.testclient import TestClient

from app.main import create_app


# -- telemetry endpoints (mock provider) --------------------------------------

def test_robot_state_fields(sim_settings):
    with TestClient(create_app(sim_settings)) as client:
        client.post("/api/hardware/refresh")
        res = client.get("/api/robot/state")
        assert res.status_code == 200
        body = res.json()
        assert body["connection"] == "connected"
        assert body["source"] == "simulated"
        assert body["operational"] == "idle"
        assert body["calibration_state"] == "uncalibrated"
        assert body["motors_responding"] == 8
        assert body["motors_expected"] == 8
        assert body["measurement_state"] in ("available", "unavailable")

        status = client.get("/api/robot/status")
        assert status.status_code == 200
        assert status.json()["source"] == "simulated"
        diagnostics = client.get("/api/robot/diagnostics")
        assert diagnostics.status_code == 200
        assert diagnostics.json()["provider"] == "mock"


def test_robot_telemetry_motors(sim_settings):
    with TestClient(create_app(sim_settings)) as client:
        client.post("/api/hardware/refresh")
        deadline = time.monotonic() + 2.0
        while True:
            res = client.get("/api/robot/telemetry")
            assert res.status_code == 200
            body = res.json()
            if body["can"]["up"] is True or time.monotonic() >= deadline:
                break
            time.sleep(0.05)
        assert body["source"] == "simulated"
        assert body["simulated"] is True
        assert len(body["motors"]) == 8
        j1 = body["motors"][0]
        assert j1["joint"] == "J1"
        assert j1["position_rad"] is not None
        assert j1["enabled"] is False  # mock robot is never armed
        assert j1["last_feedback_at"] is not None
        assert j1["source"] == "simulated"
        assert body["can"]["interface"] == "can0"
        assert body["can"]["up"] is True
        camera_ids = {camera["id"] for camera in body["cameras"]}
        assert {"wrist_right", "wrist_left", "virtual_arm"} <= camera_ids
        # Central discovery is real even in simulation mode; without /dev
        # camera aliases the wrist cameras are reported absent, not synthetic.
        assert body["cameras"][0]["present"] is False
        assert body["cameras"][0]["source"] == "unavailable"


def test_motors_cameras_can_sub_endpoints(sim_settings):
    with TestClient(create_app(sim_settings)) as client:
        client.post("/api/hardware/refresh")
        deadline = time.monotonic() + 2.0
        while True:
            can = client.get("/api/robot/can").json()
            if can["bitrate"] is not None or time.monotonic() >= deadline:
                break
            time.sleep(0.05)
        assert len(client.get("/api/robot/motors").json()) == 8
        camera_ids = {camera["id"] for camera in client.get("/api/robot/cameras").json()}
        assert {"wrist_right", "wrist_left", "virtual_arm"} <= camera_ids
        assert can["bitrate"] == 1_000_000


def test_hardware_mode_telemetry_is_honest(hw_settings):
    """Physical mode with no hardware: no invented values."""
    from app.hardware.openarm_provider import OpenArmHardwareProvider

    class _NoRunner:
        def available(self, executable: str) -> bool:
            return False

        async def run(self, argv, *, timeout, interrupt_on_timeout=False):
            raise AssertionError("no external command may run")

    provider = OpenArmHardwareProvider(hw_settings, runner=_NoRunner())
    with TestClient(create_app(hw_settings, provider=provider)) as client:
        client.post("/api/hardware/refresh")
        deadline = time.monotonic() + 2.0
        while True:
            body = client.get("/api/robot/telemetry").json()
            if body["connection"] != "connecting" or time.monotonic() >= deadline:
                break
            time.sleep(0.05)
        assert body["simulated"] is False
        assert body["source"] == "physical"
        assert body["connection"] in ("disconnected", "unknown")
        for motor in body["motors"]:
            assert motor["position_rad"] is None
            assert motor["enabled"] is None
            assert motor["last_feedback_at"] is None
        assert body["can"]["up"] in (False, None)


# -- telemetry websocket -------------------------------------------------------

def test_telemetry_websocket_streams(sim_settings):
    with TestClient(create_app(sim_settings)) as client:
        with client.websocket_connect("/ws/telemetry") as ws:
            first = ws.receive_json()
            assert first["type"] == "robot_telemetry"
            assert len(first["telemetry"]["motors"]) == 8
            assert first["telemetry"]["captured_at"] is not None
            second = ws.receive_json()
            assert second["type"] == "robot_telemetry"


def test_telemetry_websocket_origin_rejected(sim_settings):
    with TestClient(create_app(sim_settings)) as client:
        with pytest.raises(Exception):
            with client.websocket_connect(
                "/ws/telemetry", headers={"origin": "http://evil.example"}
            ) as ws:
                ws.receive_json()
