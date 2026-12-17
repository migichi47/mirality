"""Device-readiness, runtime mode and recording workflow tests."""

import asyncio
import json
import threading
import time
from datetime import datetime, timezone
from pathlib import Path

import numpy as np
import pytest
from fastapi.testclient import TestClient

from app.cameras.capture import CapturedFrame
from app.cameras.service import CameraService
from app.core.config import load_settings
from app.hardware.mock_provider import MockHardwareProvider
from app.main import create_app
from app.schemas.common import Mode, TelemetrySource
from tests.conftest import FakeRunner, result


class FakeCapture:
    def __init__(self, on_frame, on_error):
        self._on_frame = on_frame
        self._on_error = on_error
        self._stop = threading.Event()
        self._thread: threading.Thread | None = None
        self._running = False
        self._error = None

    @property
    def running(self):
        return self._running

    @property
    def error(self):
        return self._error

    def start(self):
        self._running = True
        self._stop.clear()

        def emit():
            sequence = 0
            while not self._stop.is_set():
                sequence += 1
                self._on_frame(CapturedFrame(
                    image=np.full((60, 80, 3), 127, dtype=np.uint8),
                    captured_at=datetime.now(timezone.utc),
                    sequence=sequence,
                    width=80,
                    height=60,
                    fps=25.0,
                ))
                time.sleep(0.02)

        self._thread = threading.Thread(target=emit, daemon=True)
        self._thread.start()

    def stop(self):
        self._stop.set()
        if self._thread is not None:
            self._thread.join(timeout=1)
            self._thread = None
        self._running = False


def fake_capture_factory(device, width, height, fps, on_frame, on_error):
    return FakeCapture(on_frame, on_error)


class FakePhysicalProvider(MockHardwareProvider):
    name = "fake-openarm"
    simulated = False

    async def read_telemetry(self):
        snapshot = await super().read_telemetry()
        snapshot.source = TelemetrySource.PHYSICAL
        return snapshot


class FakeMujocoProvider(MockHardwareProvider):
    name = "fake-mujoco"
    requires_can_bus = False


def make_provider_factories():
    return {
        Mode.HARDWARE: lambda settings, processes, ker: FakePhysicalProvider(settings),
        Mode.MUJOCO: lambda settings, processes, ker: FakeMujocoProvider(settings),
    }


def make_cameras(settings, tmp_path: Path) -> CameraService:
    dev = tmp_path / "dev"
    dev.mkdir()
    (dev / "camera_wrist_right").write_text("fake")
    (dev / "camera_wrist_left").write_text("fake")
    return CameraService(
        settings,
        dev_root=dev,
        sysfs_root=tmp_path / "sys",
        capture_factory=fake_capture_factory,
        require_char_device=False,
        discovery_interval_s=0.0,
    )


def wait_until(predicate, timeout=5.0):
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        if predicate():
            return True
        time.sleep(0.05)
    return False


def test_device_readiness_reports_real_categories(sim_settings):
    with TestClient(create_app(sim_settings)) as client:
        readiness = client.get("/api/devices/readiness").json()
        assert readiness["mode"] == "simulation"
        assert readiness["simulated"] is True
        assert set(readiness) >= {"ker", "can", "follower", "cameras", "controller"}
        assert readiness["follower"]["state"] == "unavailable"
        assert readiness["controller"]["state"] == "unavailable"
        assert "read-only" not in readiness["controller"]["message"].lower() or "unavailable" in readiness["controller"]["message"].lower()

        refreshed = client.post("/api/devices/refresh").json()
        assert refreshed["updated_at"] is not None


def test_runtime_mode_switch_and_teleoperation_guard(sim_settings):
    with TestClient(create_app(sim_settings, provider_factories=make_provider_factories())) as client:
        initial = client.get("/api/control/mode").json()
        assert initial["active_mode"] == "simulation"
        assert initial["simulated"] is True

        response = client.post("/api/control/mode", json={"mode": "hardware"})
        assert response.status_code == 200
        body = response.json()
        assert body["status"]["active_mode"] == "hardware"
        assert body["status"]["simulated"] is False
        assert body["status"]["provider"] == "fake-openarm"

        teleop = client.post("/api/control/teleoperation/start")
        assert teleop.status_code == 409
        assert "unavailable" in teleop.json()["detail"] or "blocked" in teleop.json()["detail"]

        response = client.post("/api/control/mode", json={"mode": "mujoco"})
        assert response.status_code == 200
        assert response.json()["status"]["active_mode"] == "mujoco"
        assert response.json()["status"]["simulated"] is True


def test_camera_discovery_and_preview(sim_settings, tmp_path):
    cameras = make_cameras(sim_settings, tmp_path)
    with TestClient(create_app(sim_settings, cameras=cameras)) as client:
        snapshot = client.get("/api/cameras").json()
        by_id = {camera["id"]: camera for camera in snapshot["cameras"]}
        assert by_id["wrist_right"]["present"] is True
        assert by_id["wrist_left"]["present"] is True
        assert by_id["wrist_right"]["configured"] is True

        preview = client.get("/api/cameras/wrist_right/preview")
        assert preview.status_code == 200
        body = preview.json()
        assert body["data_url"].startswith("data:image/jpeg;base64,")
        assert body["width"] == 80
        assert body["height"] == 60


def test_windows_attached_cameras_are_listed_but_not_selectable(sim_settings, tmp_path):
    runner = FakeRunner({"powershell.exe": result(stdout=json.dumps([
        {
            "FriendlyName": "Integrated Webcam",
            "Status": "OK",
            "InstanceId": "USB\\VID_1234&PID_5678\\ABC123",
        },
        {
            "FriendlyName": "Broken USB Camera",
            "Status": "Error",
            "InstanceId": "USB\\VID_9999&PID_0001\\XYZ",
        },
    ]))})
    cameras = CameraService(
        sim_settings,
        dev_root=tmp_path / "dev",
        sysfs_root=tmp_path / "sys",
        capture_factory=fake_capture_factory,
        require_char_device=False,
        runner=runner,
    )
    snapshot = asyncio.run(cameras.discover())
    windows = [camera for camera in snapshot.cameras if camera.id.startswith("windows_")]
    assert len(windows) == 2
    good = next(camera for camera in windows if camera.name == "Integrated Webcam")
    assert good.present is False
    assert good.state == "unavailable"
    assert "usbipd" in (good.error or "")
    assert good.stable_id == "USB\\VID_1234&PID_5678\\ABC123"
    broken = next(camera for camera in windows if camera.name == "Broken USB Camera")
    assert broken.present is False
    assert "Error" in (broken.error or "")


def test_virtual_arm_camera_listing_follows_pose_source(sim_settings, tmp_path):
    cameras = CameraService(
        sim_settings,
        dev_root=tmp_path / "dev",
        sysfs_root=tmp_path / "sys",
        capture_factory=fake_capture_factory,
        require_char_device=False,
        virtual_pose_source=lambda: (0.0,) * 8,
    )
    by_id = {camera.id: camera for camera in asyncio.run(cameras.discover()).cameras}
    virtual = by_id["virtual_arm"]
    assert virtual.present is True
    assert virtual.state == "detected"
    assert virtual.role == "virtual_arm"
    assert virtual.preview_url == "/api/cameras/virtual_arm/preview.mjpeg"

    no_source = CameraService(
        sim_settings,
        dev_root=tmp_path / "dev",
        sysfs_root=tmp_path / "sys",
        capture_factory=fake_capture_factory,
        require_char_device=False,
    )
    by_id = {camera.id: camera for camera in asyncio.run(no_source.discover()).cameras}
    assert by_id["virtual_arm"].present is False
    assert by_id["virtual_arm"].state == "unavailable"


def test_recording_root_status_update_and_saved_preference(tmp_path):
    config_dir = tmp_path / "mirality-config"
    settings = load_settings({
        "MIRALITY_MODE": "simulation",
        "MIRALITY_CONFIG_DIR": str(config_dir),
        "MIRALITY_RECORDING_MIN_FREE_BYTES": "1",
    })
    cameras = make_cameras(settings, tmp_path)
    with TestClient(create_app(settings, cameras=cameras)) as client:
        status = client.get("/api/recording/root")
        assert status.status_code == 200
        assert status.json()["source"] == "default"

        bad = client.post("/api/recording/root", json={"path": "relative/recordings"})
        assert bad.status_code == 422

        target = tmp_path / "chosen recordings"
        updated = client.post("/api/recording/root", json={"path": str(target), "persist": True})
        assert updated.status_code == 200, updated.text
        body = updated.json()
        assert body["root"] == str(target.resolve())
        assert body["source"] == "saved"
        assert body["persisted"] is True
        assert body["writable"] is True
        assert (config_dir / "recording.json").exists()
        assert client.get("/api/recording/devices").json()["dataset_root"] == str(target.resolve())

        created = client.post("/api/recording/sessions", json={
            "name": "path check",
            "task": "check",
            "device_id": "openarm_mujoco",
            "camera_ids": ["wrist_right"],
            "dataset_name": "chosen_dataset",
        })
        assert created.status_code == 201, created.text
        assert created.json()["dataset_path"] == str(target.resolve() / "chosen_dataset")

    reloaded = load_settings({
        "MIRALITY_MODE": "simulation",
        "MIRALITY_CONFIG_DIR": str(config_dir),
        "MIRALITY_RECORDING_MIN_FREE_BYTES": "1",
    })
    assert reloaded.recording_root == str(target.resolve())
    assert reloaded.recording_root_source == "saved"

    overridden = load_settings({
        "MIRALITY_MODE": "simulation",
        "MIRALITY_CONFIG_DIR": str(config_dir),
        "MIRALITY_RECORDING_ROOT": str(tmp_path / "env-root"),
    })
    assert overridden.recording_root == str(tmp_path / "env-root")
    assert overridden.recording_root_source == "environment"


def test_recording_directory_browser_and_folder_creation(tmp_path):
    config_dir = tmp_path / "mirality-config"
    settings = load_settings({
        "MIRALITY_MODE": "simulation",
        "MIRALITY_CONFIG_DIR": str(config_dir),
        "MIRALITY_RECORDING_MIN_FREE_BYTES": "1",
    })
    (tmp_path / "storage" / "existing").mkdir(parents=True)
    (tmp_path / "storage" / "a-file.txt").write_text("not a folder")
    with TestClient(create_app(settings)) as client:
        listing = client.get("/api/recording/browse", params={"path": str(tmp_path / "storage")})
        assert listing.status_code == 200, listing.text
        body = listing.json()
        assert body["exists"] is True
        assert body["writable"] is True
        assert body["parent"] == str(tmp_path.resolve())
        assert [entry["name"] for entry in body["entries"]] == ["existing"]
        assert {shortcut["name"] for shortcut in body["shortcuts"]} >= {"Home", "Current save location"}

        created = client.post("/api/recording/browse", json={
            "path": str(tmp_path / "storage"), "name": "new folder",
        })
        assert created.status_code == 200, created.text
        assert created.json()["path"] == str(tmp_path / "storage" / "new folder")
        assert (tmp_path / "storage" / "new folder").is_dir()

        bad = client.post("/api/recording/browse", json={
            "path": str(tmp_path / "storage"), "name": "../escape",
        })
        assert bad.status_code == 422


def test_recording_session_writes_lerobot_v21_dataset(sim_settings, tmp_path):
    settings = load_settings({
        "MIRALITY_MODE": "simulation",
        "HARDWARE_CHECK_INTERVAL": "0.2",
        "MIRALITY_RECORDING_ROOT": str(tmp_path / "recordings"),
        "MIRALITY_RECORDING_FPS": "20",
        "MIRALITY_RECORDING_MIN_FREE_BYTES": "1",
    })
    cameras = make_cameras(settings, tmp_path)
    with TestClient(create_app(settings, cameras=cameras)) as client:
        # Let the first mock telemetry frame publish.
        assert wait_until(lambda: client.get("/api/robot/telemetry").json()["measurement_state"] in {"available", "stale"})

        created = client.post("/api/recording/sessions", json={
            "name": "mock demonstration",
            "task": "mock task",
            "device_id": "openarm_mujoco",
            "camera_ids": ["wrist_right"],
            "dataset_name": "mock_dataset",
            "fps": 20,
        })
        assert created.status_code == 201, created.text
        session = created.json()

        started = client.post(f"/api/recording/sessions/{session['id']}/start")
        assert started.status_code == 200, started.text
        assert started.json()["state"] == "recording"
        blocked = client.post("/api/control/mode", json={"mode": "hardware"})
        assert blocked.status_code == 409
        time.sleep(0.25)
        stopped = client.post(f"/api/recording/sessions/{session['id']}/stop")
        assert stopped.status_code == 200, stopped.text
        assert stopped.json()["state"] == "completed"
        assert stopped.json()["frames_written"] > 0

        dataset = tmp_path / "recordings" / "mock_dataset"
        parquet = dataset / "data" / "chunk-000" / "episode_000000.parquet"
        video = dataset / "videos" / "chunk-000" / "observation.images.wrist_right" / "episode_000000.mp4"
        info = dataset / "meta" / "info.json"
        assert parquet.exists() and parquet.stat().st_size > 0
        assert video.exists() and video.stat().st_size > 0
        metadata = json.loads(info.read_text())
        assert metadata["codebase_version"] == "v2.1"
        assert metadata["total_episodes"] == 1
        assert metadata["total_videos"] == 1
        assert "observation.images.wrist_right" in metadata["features"]

        import pyarrow.parquet as pq

        rows = pq.ParquetFile(parquet).metadata.num_rows
        assert rows == stopped.json()["frames_written"]

        history = client.get("/api/recording/history").json()["datasets"]
        assert history[0]["dataset_name"] == "mock_dataset"
        assert history[0]["total_episodes"] == 1
