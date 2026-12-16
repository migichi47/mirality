"""HTTP/WebSocket surface of the KER subsystem with a fake device backend."""

import pytest
from fastapi.testclient import TestClient

from app.ker.service import KERService
from app.main import create_app
from tests.conftest import result
from tests.test_ker_service import FakeProcesses, PING_TEXT, FRAME_LINE, make_ker_device

pytestmark = pytest.mark.anyio

ORIGIN = {"origin": "http://localhost:3000"}


def make_ker(settings, processes, tmp_path) -> KERService:
    return KERService(
        settings, processes,
        sysfs_root=tmp_path / "sys", dev_root=tmp_path / "dev",
        udev_dirs=[tmp_path / "udev"], include_roots=[tmp_path / "include"],
        libusb_library_present=lambda: True, platform="linux", settle_s=0.01,
    )


def test_status_starts_not_detected(sim_settings, tmp_path):
    ker = make_ker(sim_settings, FakeProcesses(), tmp_path)
    with TestClient(create_app(sim_settings, ker=ker)) as client:
        body = client.get("/api/ker/status").json()
        assert body["device"] == "openarm-ker"
        assert body["leader"] == "ker"
        assert body["phase"] == "not_detected"
        assert body["usb"]["checked"] is True
        assert body["stream"]["state"] == "stopped"
        assert body["telemetry"] is None


def test_detect_endpoint(sim_settings, tmp_path):
    make_ker_device(tmp_path / "sys", tmp_path / "dev")
    ker = make_ker(sim_settings, FakeProcesses(), tmp_path)
    with TestClient(create_app(sim_settings, ker=ker)) as client:
        body = client.post("/api/ker/detect").json()
        assert body["phase"] == "usb_detected"
        assert body["usb"]["device"]["usb_id"] == "303a:4002"
        assert body["usb"]["device"]["accessible"] is True


def test_diagnostics_endpoint(sim_settings, tmp_path):
    (tmp_path / "udev").mkdir()
    ker = make_ker(sim_settings, FakeProcesses(executables={"lsusb"}), tmp_path)
    with TestClient(create_app(sim_settings, ker=ker)) as client:
        body = client.get("/api/ker/diagnostics").json()
        ids = {check["id"] for check in body["checks"]}
        assert {"platform", "lsusb", "usb_enumeration", "libusb", "ker_cli", "udev_rule"} <= ids
        statuses = {check["id"]: check["status"] for check in body["checks"]}
        assert statuses["platform"] == "pass"
        assert statuses["ker_cli"] == "fail"
        assert statuses["udev_rule"] == "fail"
        assert body["windows_usb_state"] == "unknown"


def test_ping_endpoint_success_and_failure(sim_settings, tmp_path):
    make_ker_device(tmp_path / "sys", tmp_path / "dev")
    processes = FakeProcesses(
        {("openarm-ker-cli", "ping"): result(PING_TEXT)},
        executables={"openarm-ker-cli"},
    )
    ker = make_ker(sim_settings, processes, tmp_path)
    with TestClient(create_app(sim_settings, ker=ker)) as client:
        body = client.post("/api/ker/ping").json()
        assert body["ok"] is True
        assert body["firmware"] == "v1.0.0"
        assert body["firmware_matches"] is True
        assert client.get("/api/ker/status").json()["phase"] == "connected"

        processes.results[("openarm-ker-cli", "ping")] = result(
            stderr="Error: no response from the device.", exit_code=1
        )
        body = client.post("/api/ker/ping").json()
        assert body["ok"] is False
        assert "no response" in body["error"]


def test_stream_start_stop_endpoints(sim_settings, tmp_path):
    make_ker_device(tmp_path / "sys", tmp_path / "dev")
    processes = FakeProcesses(executables={"lsusb", "openarm-ker-cli"})
    ker = make_ker(sim_settings, processes, tmp_path)
    with TestClient(create_app(sim_settings, ker=ker)) as client:
        started = client.post("/api/ker/stream/start").json()
        assert started["state"] == "running"

        processes.emit("ker-stream", FRAME_LINE)
        status = client.get("/api/ker/status").json()
        assert status["phase"] == "streaming"
        assert status["telemetry"]["rate_hz"] == 249.8
        assert len(status["telemetry"]["channels"]) == 16

        duplicate = client.post("/api/ker/stream/start")
        assert duplicate.status_code == 409

        busy = client.post("/api/ker/ping")
        assert busy.status_code == 409

        stopped = client.post("/api/ker/stream/stop").json()
        assert stopped["state"] == "stopped"

        again = client.post("/api/ker/stream/stop")
        assert again.status_code == 409


def test_stream_start_blocked_without_device(sim_settings, tmp_path):
    ker = make_ker(sim_settings, FakeProcesses(executables={"openarm-ker-cli"}), tmp_path)
    with TestClient(create_app(sim_settings, ker=ker)) as client:
        response = client.post("/api/ker/stream/start")
        assert response.status_code == 503
        assert "303a:4002" in response.json()["detail"]


def test_ker_websocket_pushes_status(sim_settings, tmp_path):
    make_ker_device(tmp_path / "sys", tmp_path / "dev")
    processes = FakeProcesses(executables={"lsusb", "openarm-ker-cli"})
    ker = make_ker(sim_settings, processes, tmp_path)
    with TestClient(create_app(sim_settings, ker=ker)) as client:
        with client.websocket_connect("/ws/ker", headers=ORIGIN) as ws:
            first = ws.receive_json()
            assert first["type"] == "ker_snapshot"
            assert first["status"]["phase"] == "usb_detected"

            client.post("/api/ker/stream/start")
            seen_streaming = False
            for _ in range(20):
                message = ws.receive_json()
                if message["status"]["stream"]["state"] == "running":
                    seen_streaming = True
                    break
            assert seen_streaming


def test_ker_websocket_rejects_foreign_origin(sim_settings, tmp_path):
    ker = make_ker(sim_settings, FakeProcesses(), tmp_path)
    with TestClient(create_app(sim_settings, ker=ker)) as client:
        from starlette.websockets import WebSocketDisconnect
        with pytest.raises(WebSocketDisconnect) as excinfo:
            with client.websocket_connect("/ws/ker", headers={"origin": "https://evil.example"}) as ws:
                ws.receive_json()
        assert excinfo.value.code == 1008
