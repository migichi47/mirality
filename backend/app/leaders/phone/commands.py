"""Dispatch for phone-leader protocol-v1 commands.

Every command is validated by pydantic before it reaches here; this module
re-validates ownership and routing for each message so a token alone never
grants motion.
"""

import time

from app.core.logging import get_logger
from app.leaders.base import LeaderKind
from app.leaders.manager import LeaderManager, OwnershipError, RoutingError
from app.leaders.phone.pairing import PhoneLeader
from app.leaders.phone.schemas import (
    AckMessage,
    ClaimCommand,
    ErrorMessage,
    GripperCommand,
    JointTargetCommand,
    JointTargetsCommand,
    PingMessage,
    PhoneCommand,
    PongMessage,
    ReleaseCommand,
    SimActionCommand,
    SimCommandMessage,
    StopCommand,
)
from app.schemas.robot import SimCommandAction
from app.simulation.engine import TargetError

log = get_logger("leaders.phone.commands")


class CommandError(RuntimeError):
    def __init__(self, code: str, message: str) -> None:
        super().__init__(message)
        self.code = code


async def apply_command(
    manager: LeaderManager,
    leader: PhoneLeader,
    owns_target: bool,
    command: PhoneCommand,
) -> None:
    """Apply a validated command. Raises CommandError/RoutingError/OwnershipError."""
    if isinstance(command, PingMessage):
        return
    if isinstance(command, (ClaimCommand, ReleaseCommand)):
        return  # handled by the session loop (they change ownership state)

    sim = manager.resolve_target(LeaderKind.PHONE, command.target)  # raises RoutingError
    if not owns_target:
        raise OwnershipError("this phone does not own the mujoco target — send a claim first")

    if isinstance(command, StopCommand):
        await sim.sim_command(SimCommandAction.STOP)
    elif isinstance(command, SimCommandMessage):
        await sim.sim_command(SimCommandAction(command.action))
    elif isinstance(command, JointTargetsCommand):
        await sim.sim_set_targets(command.targets)
    elif isinstance(command, JointTargetCommand):
        index = command.joint_index()
        await sim.sim_set_joint(index, command.position)
    elif isinstance(command, GripperCommand):
        await sim.sim_set_gripper(position=command.position, action=command.action)
    elif isinstance(command, SimActionCommand):
        await sim.sim_apply_action(command.name)
    else:
        raise CommandError("unknown_command", f"unhandled command type {command.type!r}")


def error_message(exc: Exception, sequence: int = 0) -> ErrorMessage:
    if isinstance(exc, RoutingError):
        return ErrorMessage(sequence=sequence, code="target_unavailable", message=str(exc))
    if isinstance(exc, OwnershipError):
        return ErrorMessage(sequence=sequence, code="not_target_owner", message=str(exc))
    if isinstance(exc, TargetError):
        return ErrorMessage(sequence=sequence, code="invalid_target", message=str(exc))
    if isinstance(exc, CommandError):
        return ErrorMessage(sequence=sequence, code=exc.code, message=str(exc))
    if isinstance(exc, ValueError):
        return ErrorMessage(sequence=sequence, code="invalid_command", message=str(exc))
    return ErrorMessage(sequence=sequence, code="internal", message=f"{type(exc).__name__}: {exc}")


def ack(sequence: int, applied: str) -> AckMessage:
    return AckMessage(sequence=sequence, applied=applied)


def pong(sequence: int, timestamp: float) -> PongMessage:
    return PongMessage(sequence=sequence, timestamp=time.time() * 1000 if not timestamp else timestamp)
