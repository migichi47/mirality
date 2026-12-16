"""Phone-leader wire protocol, version 1.

All messages are JSON over the phone WebSocket. Client → server messages carry
``protocolVersion``, ``type``, ``sequence`` and ``timestamp`` (unix ms).
Server → client messages are ``welcome``, ``ack``, ``error``, ``pong``,
``leader_state`` and ``robot_telemetry``.
"""

import math
from typing import Annotated, Literal

from pydantic import BaseModel, Field, field_validator

from app.schemas.robot import JointLimit

PROTOCOL_VERSION = 1
JOINT_NAMES = tuple(f"J{i}" for i in range(1, 9))  # J1..J8, J8 = gripper


class _Envelope(BaseModel):
    protocol_version: Literal[1] = Field(alias="protocolVersion")
    sequence: int = Field(default=0, ge=0)
    timestamp: float = Field(default=0, ge=0)


class HelloMessage(_Envelope):
    """First message on the socket: authenticates the phone session."""

    type: Literal["hello"] = "hello"
    token: str = Field(min_length=8, max_length=256)
    target: str = "mujoco"
    device_name: str | None = Field(default=None, max_length=80)


class JointTargetCommand(_Envelope):
    """Move one joint to an absolute position in radians."""

    type: Literal["joint_target"] = "joint_target"
    target: str = "mujoco"
    # Either a name ("J1".."J8") or a 1-based index is accepted.
    joint: str = Field(min_length=1, max_length=8)
    position: float

    @field_validator("position")
    @classmethod
    def _finite(cls, value: float) -> float:
        if not math.isfinite(value):
            raise ValueError("position must be finite")
        return value

    def joint_index(self) -> int:
        label = self.joint.strip().upper()
        if label in JOINT_NAMES:
            return JOINT_NAMES.index(label) + 1
        if label.isdigit() and 1 <= int(label) <= 8:
            return int(label)
        raise ValueError(f"unknown joint {self.joint!r}; expected J1..J8")


class JointTargetsCommand(_Envelope):
    """Set all J1..J8 targets at once (radians, limit-checked downstream)."""

    type: Literal["joint_targets"] = "joint_targets"
    target: str = "mujoco"
    targets: list[float] = Field(min_length=8, max_length=8)

    @field_validator("targets")
    @classmethod
    def _finite(cls, values: list[float]) -> list[float]:
        if any(not math.isfinite(v) for v in values):
            raise ValueError("targets must be finite numbers")
        return values


class GripperCommand(_Envelope):
    type: Literal["gripper"] = "gripper"
    target: str = "mujoco"
    position: float | None = None
    action: Literal["open", "close"] | None = None

    @field_validator("position")
    @classmethod
    def _finite(cls, value: float | None) -> float | None:
        if value is not None and not math.isfinite(value):
            raise ValueError("position must be finite")
        return value


class SimCommandMessage(_Envelope):
    type: Literal["sim_command"] = "sim_command"
    target: str = "mujoco"
    action: Literal["start", "pause", "resume", "reset", "stop"]


class SimActionCommand(_Envelope):
    type: Literal["action"] = "action"
    target: str = "mujoco"
    name: Literal["lift", "home"]


class StopCommand(_Envelope):
    """Freeze the arm where it is (position hold). Equivalent of sim 'stop'."""

    type: Literal["stop"] = "stop"
    target: str = "mujoco"


class PingMessage(_Envelope):
    type: Literal["ping"] = "ping"


class ClaimCommand(_Envelope):
    type: Literal["claim"] = "claim"
    target: str = "mujoco"


class ReleaseCommand(_Envelope):
    type: Literal["release"] = "release"
    target: str = "mujoco"


PhoneCommand = Annotated[
    HelloMessage
    | JointTargetCommand
    | JointTargetsCommand
    | GripperCommand
    | SimCommandMessage
    | SimActionCommand
    | StopCommand
    | PingMessage
    | ClaimCommand
    | ReleaseCommand,
    Field(discriminator="type"),
]


# -- server → client --------------------------------------------------------


class _ServerMessage(BaseModel):
    protocol_version: Literal[1] = Field(default=1, serialization_alias="protocolVersion")


class WelcomeMessage(_ServerMessage):
    type: Literal["welcome"] = "welcome"
    leader_id: str
    owns_target: bool
    target: str
    sim_state: str | None = None
    command_hz: float
    limits: list[JointLimit] = []


class AckMessage(_ServerMessage):
    type: Literal["ack"] = "ack"
    sequence: int
    ok: bool = True
    applied: str


class ErrorMessage(_ServerMessage):
    type: Literal["error"] = "error"
    sequence: int = 0
    code: str
    message: str


class PongMessage(_ServerMessage):
    type: Literal["pong"] = "pong"
    sequence: int = 0
    timestamp: float = 0


class LeaderStateMessage(_ServerMessage):
    """Ownership/session change pushed to the phone."""

    type: Literal["leader_state"] = "leader_state"
    owns_target: bool
    target: str
    reason: str | None = None
