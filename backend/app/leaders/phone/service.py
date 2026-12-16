"""Phone leader provider: sessions, WebSocket loop, telemetry streaming.

A phone session starts as ``paired`` after a successful code redemption and
becomes ``connected`` while its command WebSocket is open. The first socket
message must be ``hello`` carrying the session token within the auth timeout;
anything else closes the socket with 1008.

Ownership: the first connected phone to ``claim`` (or auto-claim on hello)
owns the ``mujoco`` target. Other connected phones receive telemetry but
their motion commands are rejected until they claim a free target.

Safety: when the owning phone disconnects, the manager releases the target
and the simulation is told to hold position (``stop_motion``) — a dropped
connection can never leave motion running.
"""

import asyncio
import contextlib
import json
import time
from dataclasses import dataclass, field

from fastapi import WebSocket, WebSocketDisconnect
from pydantic import TypeAdapter

from app.core.config import Settings
from app.core.logging import get_logger
from app.leaders.base import LeaderInfo, LeaderKind, LeaderProvider
from app.leaders.manager import TARGET_MUJOCO, LeaderManager, RoutingError
from app.leaders.phone import commands
from app.leaders.phone.pairing import PairingError, PairingService, PhoneLeader
from app.leaders.phone.schemas import (
    ClaimCommand,
    ErrorMessage,
    HelloMessage,
    LeaderStateMessage,
    PingMessage,
    PhoneCommand,
    ReleaseCommand,
    WelcomeMessage,
)
from app.schemas.common import ConnectionState
from app.schemas.robot import RobotTelemetryMessage, SimCommandAction, SimulationStatus
from app.services.hardware_manager import HardwareManager

log = get_logger("leaders.phone")

_HELLO_TIMEOUT_S = 5.0
_RATE_WINDOW_S = 1.0


@dataclass
class PhoneSession:
    leader_id: str
    websocket: WebSocket
    connected_at: float = field(default_factory=time.monotonic)
    command_times: list[float] = field(default_factory=list)


class PhoneLeaderProvider(LeaderProvider):
    kind = LeaderKind.PHONE

    def __init__(self, settings: Settings) -> None:
        self._settings = settings
        self.pairing = PairingService(settings)
        self._sessions: dict[str, PhoneSession] = {}

    # -- LeaderProvider ---------------------------------------------------

    def leaders(self) -> list[LeaderInfo]:
        return [self._info(leader) for leader in self.pairing.list_leaders()]

    def leader(self, leader_id: str) -> LeaderInfo | None:
        leader = self.pairing.get(leader_id)
        return self._info(leader) if leader is not None else None

    async def disconnect(self, leader_id: str) -> bool:
        session = self._sessions.get(leader_id)
        if session is None:
            return False
        with contextlib.suppress(Exception):
            await session.websocket.close(code=1000, reason="disconnected by dashboard")
        return True

    async def revoke(self, leader_id: str) -> bool:
        await self.disconnect(leader_id)
        return self.pairing.revoke(leader_id)

    async def aclose(self) -> None:
        for session in list(self._sessions.values()):
            with contextlib.suppress(Exception):
                await session.websocket.close(code=1001, reason="backend shutting down")

    def _info(self, leader: PhoneLeader) -> LeaderInfo:
        connected = leader.id in self._sessions
        return LeaderInfo(
            id=leader.id,
            kind=LeaderKind.PHONE,
            label=leader.label,
            connection=ConnectionState.CONNECTED if connected else ConnectionState.DISCONNECTED,
            paired=True,
            authorized=leader.revoked_at is None,
            streaming=connected,
            target=TARGET_MUJOCO,
            paired_at=leader.paired_at.isoformat(),
            last_seen_at=leader.last_seen_at.isoformat() if leader.last_seen_at else None,
            session_expires_at=leader.expires_at.isoformat(),
            revoked=leader.revoked_at is not None,
        )

    # -- websocket session ---------------------------------------------------

    def _rate_ok(self, session: PhoneSession) -> bool:
        now = time.monotonic()
        session.command_times[:] = [t for t in session.command_times if now - t < _RATE_WINDOW_S]
        if len(session.command_times) >= self._settings.phone_command_hz * _RATE_WINDOW_S:
            return False
        session.command_times.append(now)
        return True

    async def handle_socket(self, websocket: WebSocket, manager: LeaderManager, hardware: HardwareManager) -> None:
        await websocket.accept()
        session: PhoneSession | None = None
        try:
            hello = await self._read_hello(websocket)
            leader = self.pairing.authenticate(hello.token)
            if hello.device_name:
                leader.label = hello.device_name[:80]
            target = manager.normalize_target(hello.target)
            if target != TARGET_MUJOCO:
                # resolve_target raises the informative RoutingError.
                manager.resolve_target(LeaderKind.PHONE, target)
            owns = await manager.claim(leader.id, target)
            session = PhoneSession(leader_id=leader.id, websocket=websocket)
            self._sessions[leader.id] = session
            sim_status = await self._sim_status(manager)
            await websocket.send_text(
                WelcomeMessage(
                    leader_id=leader.id, owns_target=owns, target=target,
                    sim_state=sim_status.state.value if sim_status else None,
                    command_hz=self._settings.phone_command_hz,
                    limits=sim_status.limits if sim_status else [],
                ).model_dump_json(by_alias=True)
            )
            if not owns:
                await websocket.send_text(
                    LeaderStateMessage(
                        owns_target=False, target=target,
                        reason=f"target owned by {manager.owner(target)}",
                    ).model_dump_json(by_alias=True)
                )
            await self._run_session(websocket, manager, hardware, session, owns)
        except (WebSocketDisconnect, asyncio.TimeoutError):
            pass
        except PairingError as exc:
            await self._close(websocket, code=1008, reason=str(exc))
        except (RoutingError, ValueError) as exc:
            await self._close(websocket, code=1008, reason=str(exc))
        finally:
            if session is not None:
                self._sessions.pop(session.leader_id, None)
                was_owner = manager.owner(TARGET_MUJOCO) == session.leader_id
                await manager.release(session.leader_id)
                if was_owner:
                    await self._hold_position(manager)
            with contextlib.suppress(Exception):
                await websocket.close()

    async def _read_hello(self, websocket: WebSocket) -> HelloMessage:
        raw = await asyncio.wait_for(websocket.receive_text(), timeout=_HELLO_TIMEOUT_S)
        return HelloMessage.model_validate(json.loads(raw))

    async def _run_session(
        self,
        websocket: WebSocket,
        manager: LeaderManager,
        hardware: HardwareManager,
        session: PhoneSession,
        owns: bool,
    ) -> None:
        leader = self.pairing.get(session.leader_id)
        assert leader is not None

        async def send_telemetry() -> None:
            latest = hardware.telemetry.latest
            last_sent = latest.captured_at if latest else None
            if latest is not None:
                await websocket.send_text(RobotTelemetryMessage(telemetry=latest).model_dump_json())
            while True:
                frame = await hardware.telemetry.wait_for_frame(last_sent)
                await websocket.send_text(RobotTelemetryMessage(telemetry=frame).model_dump_json())
                last_sent = frame.captured_at

        owns_flag = owns

        async def receive_commands() -> None:
            nonlocal owns_flag
            while True:
                raw = await websocket.receive_text()
                owns_flag = await self._dispatch(websocket, manager, leader, session, owns_flag, raw)

        tasks = {asyncio.create_task(send_telemetry()), asyncio.create_task(receive_commands())}
        try:
            done, _ = await asyncio.wait(tasks, return_when=asyncio.FIRST_COMPLETED)
            for task in done:
                if (exc := task.exception()) is not None and not isinstance(exc, WebSocketDisconnect):
                    log.error("phone session task failed", extra={"error": repr(exc)})
        finally:
            for task in tasks:
                task.cancel()
            await asyncio.gather(*tasks, return_exceptions=True)

    async def _dispatch(
        self,
        websocket: WebSocket,
        manager: LeaderManager,
        leader: PhoneLeader,
        session: PhoneSession,
        owns: bool,
        raw: str,
    ) -> bool:
        try:
            data = json.loads(raw)
            command = _parse_command(data)
        except Exception:
            await websocket.send_text(
                ErrorMessage(code="invalid_command", message="unparseable or unsupported message").model_dump_json(by_alias=True)
            )
            return owns

        if not self._rate_ok(session):
            await websocket.send_text(
                ErrorMessage(sequence=command.sequence, code="rate_limited",
                             message="command rate exceeded").model_dump_json(by_alias=True)
            )
            return owns

        try:
            if isinstance(command, PingMessage):
                await websocket.send_text(commands.pong(command.sequence, command.timestamp).model_dump_json(by_alias=True))
                return owns
            if isinstance(command, ClaimCommand):
                # resolve_target enforces the routing table (rejects "physical").
                manager.resolve_target(LeaderKind.PHONE, command.target)
                owns = await manager.claim(leader.id, manager.normalize_target(command.target))
                await websocket.send_text(
                    LeaderStateMessage(owns_target=owns, target=command.target,
                                       reason=None if owns else "target is owned by another leader").model_dump_json(by_alias=True)
                )
                return owns
            if isinstance(command, ReleaseCommand):
                await manager.release(leader.id, manager.normalize_target(command.target))
                owns = False
                await self._hold_position(manager)
                await websocket.send_text(
                    LeaderStateMessage(owns_target=False, target=command.target, reason="released").model_dump_json(by_alias=True)
                )
                return owns

            await commands.apply_command(manager, leader, owns, command)
            self.pairing.touch(leader.id)
            await websocket.send_text(commands.ack(command.sequence, command.type).model_dump_json(by_alias=True))
        except Exception as exc:
            await websocket.send_text(commands.error_message(exc, command.sequence).model_dump_json(by_alias=True))
        return owns

    async def _sim_status(self, manager: LeaderManager) -> SimulationStatus | None:
        try:
            sim = manager.resolve_target(LeaderKind.PHONE, TARGET_MUJOCO)
            return await sim.sim_status()
        except RoutingError:
            return None

    async def _hold_position(self, manager: LeaderManager) -> None:
        """Freeze the arm after the owner leaves so no ramp keeps running."""
        try:
            sim = manager.resolve_target(LeaderKind.PHONE, TARGET_MUJOCO)
        except RoutingError:
            return
        with contextlib.suppress(Exception):
            await sim.sim_command(SimCommandAction.STOP)

    async def _close(self, websocket: WebSocket, *, code: int, reason: str) -> None:
        with contextlib.suppress(Exception):
            await websocket.close(code=code, reason=reason[:120])


_PhoneCommandAdapter = TypeAdapter(PhoneCommand)


def _parse_command(data: dict) -> PhoneCommand:
    if data.get("type") == "hello":
        raise ValueError("hello must be the first message")
    return _PhoneCommandAdapter.validate_python(data)
