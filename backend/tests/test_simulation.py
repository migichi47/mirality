"""MuJoCo engine + simulation provider + simulation API tests.

The engine tests run the real MuJoCo physics (no GPU needed); they are
skipped only if the optional simulation dependencies are missing.
"""

import math
import time

import pytest

mujoco = pytest.importorskip("mujoco", reason="mujoco is not installed")
pytest.importorskip("openarm_mujoco", reason="openarm-mujoco is not installed")

from fastapi.testclient import TestClient

from app.core.config import load_settings
from app.hardware.base import SimulationCapable
from app.hardware.mujoco_provider import MujocoSimulationProvider
from app.main import create_app
from app.schemas.common import CalibrationState, CheckStatus, ConnectionState, OperationalState
from app.schemas.robot import SimEngineState
from app.simulation.engine import GRIPPER_OPEN, HOME_POSE, MujocoEngine, TargetError


@pytest.fixture(scope="module")
def engine():
    eng = MujocoEngine()
    eng.start()
    yield eng
    eng.shutdown()


@pytest.fixture(scope="module")
def mujoco_settings():
    return load_settings({"MIRALITY_MODE": "mujoco", "HARDWARE_CHECK_INTERVAL": "0.2"})


# -- engine -----------------------------------------------------------------

def test_engine_loads_real_model(engine):
    assert engine.state is SimEngineState.RUNNING
    assert len(engine.limits) == 8
    j1 = engine.limits[0]
    assert j1.joint == "J1" and j1.min < j1.max
    deadline = time.monotonic() + 2.0
    snap = engine.snapshot()
    while snap.sim_time_s == 0 and time.monotonic() < deadline:
        time.sleep(0.01)
        snap = engine.snapshot()
    assert snap.positions is not None and len(snap.positions) == 8
    assert snap.sim_time_s is not None and snap.sim_time_s > 0
    # home keyframe: J4 bent 90 degrees
    assert snap.positions[3] == pytest.approx(math.pi / 2, abs=0.05)


def test_engine_physics_reaches_target(engine):
    engine.reset()
    target = [0.3, 0.0, 0.0, 1.2, 0.0, 0.0, 0.0, 0.0]
    engine.set_targets(target)
    deadline = time.monotonic() + 10.0
    while time.monotonic() < deadline:
        snap = engine.snapshot()
        if abs(snap.positions[0] - 0.3) < 0.05:
            break
        time.sleep(0.05)
    assert abs(engine.snapshot().positions[0] - 0.3) < 0.05
    engine.reset()


def test_engine_target_validation(engine):
    with pytest.raises(TargetError):
        engine.set_targets([0.0] * 7)  # wrong count
    with pytest.raises(TargetError):
        engine.set_targets([0.0] * 7 + [float("nan")])
    j2 = engine.limits[1]
    out = [0.0] * 8
    out[1] = j2.max + 1.0
    with pytest.raises(TargetError, match="outside limits"):
        engine.set_targets(out)


def test_engine_gripper(engine):
    engine.reset()
    engine.set_gripper(action="open")
    time.sleep(2.5)
    open_pos = engine.snapshot().positions[7]
    assert open_pos == pytest.approx(GRIPPER_OPEN, abs=0.15)
    engine.set_gripper(action="close")
    time.sleep(2.5)
    assert abs(engine.snapshot().positions[7]) < abs(open_pos)


def test_engine_pause_resume_reset(engine):
    engine.reset()
    engine.set_targets([0.4, 0.4, 0.0, 1.0, 0.0, 0.0, 0.0, 0.0])
    time.sleep(0.3)
    engine.pause()
    assert engine.state is SimEngineState.PAUSED
    t1 = engine.snapshot().sim_time_s
    time.sleep(0.3)
    assert engine.snapshot().sim_time_s == t1  # physics frozen
    engine.resume()
    assert engine.state is SimEngineState.RUNNING
    time.sleep(0.2)
    assert engine.snapshot().sim_time_s > t1
    engine.reset()
    assert engine.snapshot().positions[3] == pytest.approx(math.pi / 2, abs=0.05)


def test_engine_stop_motion_holds(engine):
    engine.reset()
    engine.set_targets([0.5, 0.5, 0.0, 1.0, 0.0, 0.0, 0.0, 0.0])
    time.sleep(0.4)
    engine.stop_motion()
    pos = engine.snapshot().positions[0]
    time.sleep(0.4)
    assert abs(engine.snapshot().positions[0] - pos) < 0.05
    engine.reset()


def test_engine_lift_action_raises_ee(engine):
    engine.reset()
    z_home = engine.snapshot().ee_position[2]
    engine.apply_action("lift")
    time.sleep(3.0)
    assert engine.snapshot().ee_position[2] > z_home + 0.05
    engine.reset()


def test_engine_unknown_action(engine):
    with pytest.raises(TargetError):
        engine.apply_action("spin_wildly")


# -- provider ----------------------------------------------------------------

@pytest.fixture()
def mujoco_provider(mujoco_settings):
    provider = MujocoSimulationProvider(mujoco_settings)
    provider.engine.start()
    yield provider
    provider.engine.shutdown()


def test_provider_is_simulation_capable(mujoco_provider):
    assert isinstance(mujoco_provider, SimulationCapable)
    assert mujoco_provider.simulated is True
    assert mujoco_provider.requires_can_bus is False


@pytest.mark.anyio
async def test_provider_checks_report_virtual(mujoco_provider):
    assert (await mujoco_provider.check_can_interface()).status is CheckStatus.SKIPPED
    probe = await mujoco_provider.probe_motors()
    assert probe.communication.status is CheckStatus.PASS
    assert len(probe.motors) == 8
    assert "simulated" in probe.communication.message


@pytest.mark.anyio
async def test_provider_readiness_and_connection(mujoco_provider):
    ready = await mujoco_provider.readiness()
    assert ready.calibrated is True
    assert ready.calibration_state == CalibrationState.CALIBRATED.value
    assert ready.operational in (OperationalState.READY.value, OperationalState.OPERATING.value)
    assert mujoco_provider.robot_connection({}, 8, 8) is ConnectionState.CONNECTED


@pytest.mark.anyio
async def test_provider_telemetry_source(mujoco_provider):
    ts = await mujoco_provider.read_telemetry()
    assert ts.source.value == "simulated"
    assert len(ts.motors) == 8
    assert ts.motors[1].position_rad is not None
    assert ts.sim_time_s is not None


# -- API ----------------------------------------------------------------------

def test_sim_status_endpoint(mujoco_settings, mujoco_provider):
    with TestClient(create_app(mujoco_settings, provider=mujoco_provider)) as client:
        res = client.get("/api/simulation/status")
        assert res.status_code == 200
        body = res.json()
        assert body["active"] is True
        assert body["state"] == "running"
        assert body["simulated"] is True
        assert len(body["limits"]) == 8
        assert "lift" in body["actions"] and "home" in body["actions"]


def test_sim_commands_endpoint(mujoco_settings, mujoco_provider):
    with TestClient(create_app(mujoco_settings, provider=mujoco_provider)) as client:
        assert client.post("/api/simulation/command", json={"action": "pause"}).json()["status"]["state"] == "paused"
        assert client.post("/api/simulation/command", json={"action": "resume"}).json()["status"]["state"] == "running"
        assert client.post("/api/simulation/command", json={"action": "reset"}).status_code == 200
        assert client.post("/api/simulation/command", json={"action": "stop"}).status_code == 200


def test_sim_targets_validation_endpoint(mujoco_settings, mujoco_provider):
    with TestClient(create_app(mujoco_settings, provider=mujoco_provider)) as client:
        bad = client.post("/api/simulation/targets", json={"targets": [0.0] * 7})
        assert bad.status_code == 422
        over = client.post("/api/simulation/targets", json={"targets": [0.0, 99.0] + [0.0] * 6})
        assert over.status_code == 422
        ok = client.post("/api/simulation/targets", json={"targets": list(HOME_POSE)})
        assert ok.status_code == 200


def test_sim_gripper_and_action_endpoints(mujoco_settings, mujoco_provider):
    with TestClient(create_app(mujoco_settings, provider=mujoco_provider)) as client:
        assert client.post("/api/simulation/gripper", json={"action": "open"}).status_code == 200
        assert client.post("/api/simulation/gripper", json={"action": "close"}).status_code == 200
        assert client.post("/api/simulation/action", json={"name": "lift"}).status_code == 200
        assert client.post("/api/simulation/action", json={"name": "home"}).status_code == 200


# -- virtual arm camera -------------------------------------------------------

def test_virtual_arm_capture_renders_frames():
    import threading

    from app.cameras.virtual_arm import VirtualArmCapture

    frames = []
    errors = []
    done = threading.Event()

    def on_frame(frame):
        frames.append(frame)
        if len(frames) >= 2:
            done.set()

    # Larger than the scene's default 640x480 offscreen framebuffer — the
    # capture must grow it instead of failing renderer creation.
    capture = VirtualArmCapture(
        pose_source=lambda: tuple(HOME_POSE),
        width=960,
        height=600,
        fps=10.0,
        on_frame=on_frame,
        on_error=errors.append,
    )
    capture.start()
    try:
        assert done.wait(timeout=15.0), f"no frames rendered; errors={errors}"
    finally:
        capture.stop()
    assert not errors
    frame = frames[-1]
    assert (frame.width, frame.height) == (960, 600)
    assert frame.image.shape == (600, 960, 3)
    assert frame.image.dtype.name == "uint8"
    assert int(frame.image.std()) > 0  # rendered scene, not a black frame


# -- isolation: sim commands can never reach a physical provider ---------------

def test_sim_endpoints_reject_mock_mode(sim_settings):
    with TestClient(create_app(sim_settings)) as client:
        assert client.get("/api/simulation/status").status_code == 409
        assert client.post("/api/simulation/command", json={"action": "pause"}).status_code == 409
        assert client.post("/api/simulation/targets", json={"targets": [0.0] * 8}).status_code == 409
        assert client.post("/api/simulation/gripper", json={"action": "open"}).status_code == 409
        assert client.post("/api/simulation/action", json={"name": "lift"}).status_code == 409


def test_sim_endpoints_reject_hardware_mode(hw_settings):
    from app.hardware.openarm_provider import OpenArmHardwareProvider

    class _NoRunner:
        def available(self, executable: str) -> bool:
            return False

        async def run(self, argv, *, timeout, interrupt_on_timeout=False):
            raise AssertionError("no external command may run")

    provider = OpenArmHardwareProvider(hw_settings, runner=_NoRunner(), platform="linux", require_char_device=False)
    with TestClient(create_app(hw_settings, provider=provider)) as client:
        res = client.post("/api/simulation/command", json={"action": "pause"})
        assert res.status_code == 409
        assert client.post("/api/simulation/targets", json={"targets": [0.0] * 8}).status_code == 409
