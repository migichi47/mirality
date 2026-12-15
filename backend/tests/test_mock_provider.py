import pytest

from app.hardware.mock_provider import MockHardwareProvider
from app.schemas.common import CheckStatus, ConnectionState
from app.services.connection_monitor import ConnectionMonitor

pytestmark = pytest.mark.anyio


async def test_mock_is_flagged_as_simulated(sim_settings):
    provider = MockHardwareProvider(sim_settings)
    assert provider.simulated is True
    for outcome in (
        await provider.check_can_adapter(),
        await provider.check_can_interface(),
        await provider.check_can_state(),
        await provider.check_leader_device(),
        await provider.probe_leader_streaming(),
        await provider.check_camera("right"),
        await provider.check_camera("left"),
    ):
        assert outcome.status is CheckStatus.PASS
        assert "simulated" in outcome.message.lower()


async def test_mock_simulates_eight_joints_with_telemetry(sim_settings):
    probe = await MockHardwareProvider(sim_settings).probe_motors()
    assert [m.id for m in probe.motors] == [1, 2, 3, 4, 5, 6, 7, 8]
    assert probe.discovery.status is CheckStatus.PASS
    assert probe.communication.status is CheckStatus.PASS
    for motor in probe.motors:
        assert motor.detected and motor.responding
        assert motor.position_rad is not None and motor.velocity_rad_s is not None
        assert 20 < motor.temperature_mos_c < 60


async def test_mock_is_never_calibrated_or_enabled(sim_settings):
    readiness = await MockHardwareProvider(sim_settings).readiness()
    assert readiness.calibrated is False
    assert readiness.enabled is False


async def test_healthy_scenario_is_connected_but_simulated(sim_settings):
    monitor = ConnectionMonitor(MockHardwareProvider(sim_settings), sim_settings)
    assert monitor.snapshot.status.robot.connection is ConnectionState.UNKNOWN
    snapshot = await monitor.run_cycle()
    status = snapshot.status
    assert status.simulated is True
    assert status.mode == "simulation"
    assert status.robot.connection is ConnectionState.CONNECTED
    assert status.robot.motors.model_dump() == {
        "expected": 8, "detected": 8, "responding_count": 8, "responding": True, "missing_ids": [],
    }
    assert status.leader.connected is True and status.leader.streaming is True
    assert status.cameras.right is True and status.cameras.left is True
    assert all(check.simulated for check in snapshot.diagnostics.checks)
    assert len(snapshot.diagnostics.checks) == 10
    assert all(check.last_success_at is not None for check in snapshot.diagnostics.checks)


async def test_partial_scenario(sim_settings):
    monitor = ConnectionMonitor(MockHardwareProvider(sim_settings, "partial"), sim_settings)
    snapshot = await monitor.run_cycle()
    status = snapshot.status
    assert status.robot.connection is ConnectionState.PARTIAL
    assert status.robot.motors.detected == 7
    assert status.robot.motors.responding_count == 6
    assert status.robot.motors.responding is False
    assert status.robot.motors.missing_ids == [8]
    assert status.leader.connected is True and status.leader.streaming is False
    assert status.cameras.right is True and status.cameras.left is False
    checks = {check.id: check for check in snapshot.diagnostics.checks}
    assert checks["can_state"].status is CheckStatus.PASS
    assert checks["motor_discovery"].status is CheckStatus.FAIL
    assert checks["motor_communication"].status is CheckStatus.FAIL
    assert checks["motor_communication"].last_success_at is None


async def test_disconnected_scenario(sim_settings):
    monitor = ConnectionMonitor(MockHardwareProvider(sim_settings, "disconnected"), sim_settings)
    snapshot = await monitor.run_cycle()
    status = snapshot.status
    assert status.robot.connection is ConnectionState.DISCONNECTED
    assert status.robot.motors.detected == 0
    assert status.robot.motors.responding is False
    assert status.leader.connected is False and status.leader.streaming is False
    assert status.cameras.right is False and status.cameras.left is False
    checks = {check.id: check for check in snapshot.diagnostics.checks}
    assert checks["backend"].status is CheckStatus.PASS
    assert checks["can_interface"].status is CheckStatus.FAIL
    for skipped in ("can_state", "motor_discovery", "motor_communication", "leader_streaming"):
        assert checks[skipped].status is CheckStatus.SKIPPED


async def test_last_success_survives_a_later_failure(sim_settings):
    provider = MockHardwareProvider(sim_settings)
    monitor = ConnectionMonitor(provider, sim_settings)
    first = await monitor.run_cycle()
    succeeded_at = {c.id: c.last_success_at for c in first.diagnostics.checks}["motor_communication"]

    provider.set_scenario("disconnected")
    second = await monitor.run_cycle()
    check = {c.id: c for c in second.diagnostics.checks}["motor_communication"]
    assert second.status.robot.connection is ConnectionState.DISCONNECTED
    assert check.status is CheckStatus.SKIPPED
    assert check.last_success_at == succeeded_at
    assert check.checked_at > succeeded_at
    assert second.version == first.version + 1
