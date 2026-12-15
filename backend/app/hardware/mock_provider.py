"""Simulated OpenArm 2.0 + KER + in-gripper cameras for development without hardware.

Everything reported here is synthetic. The provider sets ``simulated = True``
and every message says so, so a simulated "connected" can never be mistaken
for a physical connection.
"""

import math
import time
from dataclasses import dataclass
from datetime import datetime, timezone

from app.core.config import Settings
from app.hardware.base import (
    CameraSide,
    CheckOutcome,
    HardwareProvider,
    MotorProbe,
    MotorReading,
    Readiness,
    TelemetrySnapshot,
)
from app.schemas.common import CalibrationState, OperationalState, TelemetrySource


@dataclass(frozen=True)
class Scenario:
    adapter: bool = True
    can_interface: bool = True
    can_up: bool = True
    missing_motors: frozenset[int] = frozenset()
    silent_motors: frozenset[int] = frozenset()
    leader_connected: bool = True
    leader_streaming: bool = True
    camera_right: bool = True
    camera_left: bool = True


SCENARIOS: dict[str, Scenario] = {
    "healthy": Scenario(),
    "partial": Scenario(
        missing_motors=frozenset({8}),
        silent_motors=frozenset({7}),
        leader_streaming=False,
        camera_left=False,
    ),
    "disconnected": Scenario(
        adapter=False,
        can_interface=False,
        can_up=False,
        leader_connected=False,
        leader_streaming=False,
        camera_right=False,
        camera_left=False,
    ),
}


class MockHardwareProvider(HardwareProvider):
    name = "mock"
    simulated = True
    probes_are_cheap = True

    def __init__(self, settings: Settings, scenario: str | None = None) -> None:
        self._settings = settings
        self._scenario = SCENARIOS[scenario or settings.sim_scenario]
        self._t0 = time.monotonic()

    def set_scenario(self, scenario: str | Scenario) -> None:
        self._scenario = scenario if isinstance(scenario, Scenario) else SCENARIOS[scenario]

    async def check_can_adapter(self) -> CheckOutcome:
        if self._scenario.adapter:
            return CheckOutcome.ok("Simulated USB-to-CAN adapter present")
        return CheckOutcome.fail("Simulated USB-to-CAN adapter not present")

    async def check_can_interface(self) -> CheckOutcome:
        iface = self._settings.can_interface
        if self._scenario.can_interface:
            return CheckOutcome.ok(f"Simulated CAN interface {iface} present", interface=iface)
        return CheckOutcome.fail(f"Simulated CAN interface {iface} not present", interface=iface)

    async def check_can_state(self) -> CheckOutcome:
        iface = self._settings.can_interface
        if self._scenario.can_up:
            return CheckOutcome.ok(
                f"Simulated {iface} is up (CAN-FD 1 Mbps / 5 Mbps)",
                state="ERROR-ACTIVE", fd=True, bitrate=1_000_000, data_bitrate=5_000_000,
            )
        return CheckOutcome.fail(f"Simulated {iface} is down")

    async def probe_motors(self) -> MotorProbe:
        expected = self._settings.expected_motor_ids
        t = time.monotonic() - self._t0
        motors: list[MotorReading] = []
        for motor_id in expected:
            if motor_id in self._scenario.missing_motors:
                motors.append(MotorReading(id=motor_id, detected=False, responding=False))
            elif motor_id in self._scenario.silent_motors:
                motors.append(MotorReading(
                    id=motor_id, detected=True, responding=False, fault="Simulated: no response",
                ))
            else:
                omega = 0.15 + 0.03 * motor_id
                amplitude = 0.25
                motors.append(MotorReading(
                    id=motor_id,
                    detected=True,
                    responding=True,
                    enabled=False,
                    position_rad=round(amplitude * math.sin(omega * t + motor_id), 4),
                    velocity_rad_s=round(amplitude * omega * math.cos(omega * t + motor_id), 4),
                    torque_nm=round(0.05 * math.sin(0.5 * t + motor_id), 4),
                    temperature_mos_c=round(31.0 + 0.4 * motor_id + 0.5 * math.sin(0.05 * t), 1),
                    temperature_rotor_c=round(29.0 + 0.3 * motor_id + 0.5 * math.sin(0.05 * t), 1),
                ))

        detected = [m.id for m in motors if m.detected]
        responding = [m.id for m in motors if m.responding]
        missing = [m.id for m in motors if not m.detected]
        silent = [m.id for m in motors if m.detected and not m.responding]

        if missing:
            discovery = CheckOutcome.fail(
                f"Simulated discovery found {len(detected)}/{len(expected)} motors; missing IDs {missing}",
                detected_ids=detected, missing_ids=missing,
            )
        else:
            discovery = CheckOutcome.ok(
                f"Simulated discovery found all {len(expected)} motors (IDs 1-8)", detected_ids=detected,
            )
        if len(responding) == len(expected):
            communication = CheckOutcome.ok(
                f"All {len(expected)} simulated motors responding", responding_ids=responding,
            )
        else:
            communication = CheckOutcome.fail(
                f"{len(responding)}/{len(expected)} simulated motors responding",
                responding_ids=responding, silent_ids=silent + missing,
            )
        return MotorProbe(discovery=discovery, communication=communication, motors=motors)

    async def check_leader_device(self) -> CheckOutcome:
        if self._scenario.leader_connected:
            return CheckOutcome.ok("Simulated KER device present", firmware="simulated")
        return CheckOutcome.fail("Simulated KER device not present")

    async def probe_leader_streaming(self) -> CheckOutcome:
        if self._scenario.leader_streaming:
            return CheckOutcome.ok("Simulated KER encoder stream active", rate_hz=250.0, channels=16)
        return CheckOutcome.fail("Simulated KER is not streaming encoder data")

    async def check_camera(self, side: CameraSide) -> CheckOutcome:
        present = self._scenario.camera_right if side == "right" else self._scenario.camera_left
        if present:
            return CheckOutcome.ok(f"Simulated {side} in-gripper camera present")
        return CheckOutcome.fail(f"Simulated {side} in-gripper camera not present")

    async def readiness(self) -> Readiness:
        return Readiness(
            calibrated=False,
            enabled=False,
            operational=OperationalState.IDLE.value,
            calibration_state=CalibrationState.UNCALIBRATED.value,
        )

    async def read_telemetry(self) -> TelemetrySnapshot:
        probe = await self.probe_motors()
        now = datetime.now(timezone.utc)
        motors = {m.id: m for m in probe.motors}
        feedback = {m.id: now for m in probe.motors if m.responding}
        gripper = motors.get(8)
        return TelemetrySnapshot(
            source=TelemetrySource.SIMULATED,
            captured_at=now,
            motors=motors,
            motor_feedback_at=feedback,
            gripper_open_fraction=(abs(gripper.position_rad) / 0.785) if gripper and gripper.position_rad else None,
        )
