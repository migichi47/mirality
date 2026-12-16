"""Common interface every hardware provider implements.

Providers only *observe*. Nothing in this interface may enable torque, move
the robot, calibrate, or write motor/interface configuration.
"""

from abc import ABC, abstractmethod
from dataclasses import dataclass, field
from datetime import datetime
from typing import Any, Literal

from app.schemas.common import CheckStatus, ConnectionState, MeasurementState, TelemetrySource
from app.schemas.robot import SimCommandAction, SimulationStatus

CameraSide = Literal["right", "left"]

JOINT_NAMES = {1: "J1", 2: "J2", 3: "J3", 4: "J4", 5: "J5", 6: "J6", 7: "J7", 8: "J8 (gripper)"}


@dataclass
class CheckOutcome:
    status: CheckStatus
    message: str
    error: str | None = None
    hint: str | None = None
    details: dict[str, Any] = field(default_factory=dict)

    @classmethod
    def ok(cls, message: str, **details: Any) -> "CheckOutcome":
        return cls(CheckStatus.PASS, message, details=details)

    @classmethod
    def fail(cls, message: str, *, error: str | None = None, hint: str | None = None, **details: Any) -> "CheckOutcome":
        return cls(CheckStatus.FAIL, message, error=error, hint=hint, details=details)

    @classmethod
    def unknown(cls, message: str, *, error: str | None = None, hint: str | None = None, **details: Any) -> "CheckOutcome":
        return cls(CheckStatus.UNKNOWN, message, error=error, hint=hint, details=details)


@dataclass
class MotorReading:
    id: int
    detected: bool
    responding: bool
    enabled: bool | None = None
    position_rad: float | None = None
    velocity_rad_s: float | None = None
    acceleration_rad_s2: float | None = None
    torque_nm: float | None = None
    control: float | None = None
    temperature_mos_c: float | None = None
    temperature_rotor_c: float | None = None
    fault: str | None = None


@dataclass
class MotorProbe:
    discovery: CheckOutcome
    communication: CheckOutcome
    motors: list[MotorReading] = field(default_factory=list)


@dataclass
class Readiness:
    calibrated: bool | None
    enabled: bool | None
    operational: str | None = None         # OperationalState value
    calibration_state: str | None = None   # CalibrationState value


@dataclass
class TelemetrySnapshot:
    """One point-in-time telemetry read from a provider.

    Anything a provider cannot measure stays None — the API exposes it as
    unavailable rather than as zero.
    """

    source: TelemetrySource
    captured_at: datetime
    motors: dict[int, MotorReading] = field(default_factory=dict)
    motor_feedback_at: dict[int, datetime] = field(default_factory=dict)
    sim_time_s: float | None = None
    contacts: int | None = None
    gripper_open_fraction: float | None = None
    ee_position: tuple[float, float, float] | None = None
    measurement_state: MeasurementState | None = None
    measurement_error: str | None = None
    stale_after_s: float = 1.0


class HardwareProvider(ABC):
    name: str
    simulated: bool
    # Cheap probes run every monitoring cycle; expensive ones are rate-limited
    # by the monitor (HARDWARE_PROBE_INTERVAL).
    probes_are_cheap: bool = False
    # Physical providers need a CAN interface before motor probing makes sense.
    # Virtual providers (MuJoCo) report the CAN checks as not-applicable instead.
    requires_can_bus: bool = True

    @abstractmethod
    async def check_can_adapter(self) -> CheckOutcome: ...

    @abstractmethod
    async def check_can_interface(self) -> CheckOutcome: ...

    @abstractmethod
    async def check_can_state(self) -> CheckOutcome: ...

    @abstractmethod
    async def probe_motors(self) -> MotorProbe: ...

    @abstractmethod
    async def check_leader_device(self) -> CheckOutcome: ...

    @abstractmethod
    async def probe_leader_streaming(self) -> CheckOutcome: ...

    @abstractmethod
    async def check_camera(self, side: CameraSide) -> CheckOutcome: ...

    @abstractmethod
    async def readiness(self) -> Readiness: ...

    def tools(self) -> dict[str, bool]:
        return {}

    def robot_connection(
        self, checks: dict[str, Any], responding: int, expected: int
    ) -> ConnectionState | None:
        """Optional provider-specific connection derivation.

        Returning None uses the monitor's default rule (physical CAN chain).
        Virtual providers derive connection from their engine state instead.
        """
        return None

    async def read_telemetry(self) -> TelemetrySnapshot:
        """Latest joint/device telemetry. The default reports "unavailable"."""
        return TelemetrySnapshot(source=TelemetrySource.UNAVAILABLE, captured_at=datetime.now().astimezone())

    async def aclose(self) -> None:
        """Release provider resources on shutdown (default: nothing)."""


class SimulationCapable(ABC):
    """Commands a simulation provider accepts. Implemented only by the
    MuJoCo provider, so simulation commands can never reach physical hardware."""

    @abstractmethod
    async def sim_status(self) -> SimulationStatus: ...

    @abstractmethod
    async def sim_command(self, action: SimCommandAction) -> SimulationStatus: ...

    @abstractmethod
    async def sim_set_targets(self, targets: list[float]) -> SimulationStatus: ...

    @abstractmethod
    async def sim_set_joint(self, index: int, position: float) -> SimulationStatus: ...

    @abstractmethod
    async def sim_set_gripper(
        self, position: float | None = None, action: str | None = None
    ) -> SimulationStatus: ...

    @abstractmethod
    async def sim_apply_action(self, name: str) -> SimulationStatus: ...
