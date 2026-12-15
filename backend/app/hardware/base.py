"""Common interface every hardware provider implements.

Providers only *observe*. Nothing in this interface may enable torque, move
the robot, calibrate, or write motor/interface configuration.
"""

from abc import ABC, abstractmethod
from dataclasses import dataclass, field
from typing import Any, Literal

from app.schemas.common import CheckStatus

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
    position_rad: float | None = None
    velocity_rad_s: float | None = None
    torque_nm: float | None = None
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


class HardwareProvider(ABC):
    name: str
    simulated: bool
    # Cheap probes run every monitoring cycle; expensive ones are rate-limited
    # by the monitor (HARDWARE_PROBE_INTERVAL).
    probes_are_cheap: bool = False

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
