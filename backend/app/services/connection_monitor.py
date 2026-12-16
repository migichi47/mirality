"""Single shared monitoring loop.

One loop runs the provider's read-only checks and publishes an immutable
snapshot. REST handlers and every WebSocket client read that same snapshot,
so the number of connected clients never changes how often hardware is probed.
"""

import asyncio
import time
from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from datetime import datetime, timezone

from app.core.config import ROBOT_NAME, Settings
from app.core.logging import get_logger
from app.hardware.base import JOINT_NAMES, CheckOutcome, HardwareProvider, MotorProbe, MotorReading
from app.schemas.common import CalibrationState, CheckStatus, ConnectionState, OperationalState, TelemetrySource
from app.schemas.hardware import (
    CameraStatus,
    CheckReport,
    HardwareDiagnostics,
    HardwareStatus,
    LeaderStatus,
    MotorState,
    MotorSummary,
    RobotStatus,
)

log = get_logger("monitor")

CHECK_LABELS: dict[str, str] = {
    "backend": "Backend service",
    "can_adapter": "USB-to-CAN adapter",
    "can_interface": "CAN interface",
    "can_state": "CAN interface state",
    "motor_discovery": "Motor discovery (IDs 1-8)",
    "motor_communication": "Motor communication",
    "leader_device": "KER device",
    "leader_streaming": "KER encoder streaming",
    "camera_right": "Right in-gripper camera",
    "camera_left": "Left in-gripper camera",
}

PROBE_TIMEOUT_S = 30.0


@dataclass(frozen=True)
class Snapshot:
    version: int
    status: HardwareStatus
    diagnostics: HardwareDiagnostics


def _now() -> datetime:
    return datetime.now(timezone.utc)


def _as_bool(status: CheckStatus) -> bool | None:
    if status is CheckStatus.PASS:
        return True
    if status in (CheckStatus.FAIL, CheckStatus.SKIPPED):
        return False
    return None


def derive_robot_connection(checks: dict[str, CheckReport], responding: int, expected: int) -> ConnectionState:
    """Follower-robot connection, decided by motor communication alone.

    An attached adapter or an UP interface is never enough: `connected`
    requires every expected motor to have answered.
    """
    interface = checks["can_interface"].status
    state = checks["can_state"].status
    communication = checks["motor_communication"].status

    if CheckStatus.PENDING in (interface, state, communication):
        return ConnectionState.CONNECTING
    if interface is CheckStatus.FAIL or state in (CheckStatus.FAIL, CheckStatus.SKIPPED):
        return ConnectionState.DISCONNECTED
    if CheckStatus.UNKNOWN in (interface, state, communication):
        return ConnectionState.UNKNOWN
    if communication is CheckStatus.PASS and responding == expected:
        return ConnectionState.CONNECTED
    if responding > 0:
        return ConnectionState.PARTIAL
    return ConnectionState.DISCONNECTED


class ConnectionMonitor:
    def __init__(self, provider: HardwareProvider, settings: Settings) -> None:
        self._provider = provider
        self._settings = settings
        self._checks: dict[str, CheckReport] = {
            check_id: CheckReport(
                id=check_id, label=label, status=CheckStatus.PENDING,
                message="Not checked yet", simulated=provider.simulated,
            )
            for check_id, label in CHECK_LABELS.items()
        }
        self._motors: list[MotorReading] = []
        self._last_motor_probe: float | None = None
        self._last_leader_probe: float | None = None
        self._cycle = 0
        self._updated_at: datetime | None = None
        self._calibrated: bool | None = None
        self._enabled: bool | None = None
        self._operational: OperationalState = OperationalState.UNKNOWN
        self._calibration_state: CalibrationState = CalibrationState.UNKNOWN
        self._started = False
        self._closed = False
        self._task: asyncio.Task | None = None
        self._cycle_lock = asyncio.Lock()
        self._updated = asyncio.Condition()
        self._snapshot = self._build_snapshot()

    # -- lifecycle ------------------------------------------------------

    @property
    def snapshot(self) -> Snapshot:
        return self._snapshot

    async def start(self) -> None:
        if self._task is not None:
            return
        self._started = True
        self._closed = False
        self._snapshot = self._build_snapshot()
        self._task = asyncio.create_task(self._loop(), name="hardware-monitor")
        log.info(
            "hardware monitor started",
            extra={"provider": self._provider.name, "simulated": self._provider.simulated,
                   "interval_s": self._settings.check_interval_s},
        )

    async def stop(self) -> None:
        if self._task is None:
            return
        self._task.cancel()
        try:
            await self._task
        except asyncio.CancelledError:
            pass
        self._task = None
        self._closed = True
        async with self._updated:
            self._updated.notify_all()
        log.info("hardware monitor stopped")

    async def _loop(self) -> None:
        while True:
            try:
                await self.run_cycle()
            except asyncio.CancelledError:
                raise
            except Exception:
                log.exception("hardware monitoring cycle failed")
            await asyncio.sleep(self._settings.check_interval_s)

    async def wait_for_update(self, after_version: int) -> Snapshot:
        async with self._updated:
            await self._updated.wait_for(
                lambda: self._closed or self._snapshot.version > after_version
            )
            if self._closed and self._snapshot.version <= after_version:
                raise RuntimeError("hardware monitor stopped")
            return self._snapshot

    # -- one monitoring cycle -------------------------------------------

    async def run_cycle(self, *, force_probes: bool = False) -> Snapshot:
        async with self._cycle_lock:
            self._started = True
            previous = self._snapshot.status.robot.connection
            self._record("backend", CheckOutcome.ok("Mirality Core is running"), 0.0)
            await asyncio.gather(
                self._can_chain(force_probes),
                self._leader_chain(force_probes),
                self._guarded("camera_right", lambda: self._provider.check_camera("right")),
                self._guarded("camera_left", lambda: self._provider.check_camera("left")),
            )
            try:
                readiness = await asyncio.wait_for(self._provider.readiness(), self._settings.command_timeout_s)
                self._calibrated, self._enabled = readiness.calibrated, readiness.enabled
                if readiness.operational is not None:
                    self._operational = OperationalState(readiness.operational)
                if readiness.calibration_state is not None:
                    self._calibration_state = CalibrationState(readiness.calibration_state)
            except Exception:
                log.exception("readiness check failed")
                self._calibrated = self._enabled = None

            self._cycle += 1
            self._updated_at = _now()
            snapshot = self._build_snapshot()
            async with self._updated:
                self._snapshot = snapshot
                self._updated.notify_all()

            current = snapshot.status.robot.connection
            if current != previous:
                log.info(
                    "robot connection changed",
                    extra={"previous": previous, "current": current, "simulated": self._provider.simulated},
                )
            return snapshot

    def _probe_due(self, last: float | None, force: bool) -> bool:
        return (
            force
            or self._provider.probes_are_cheap
            or last is None
            or time.monotonic() - last >= self._settings.probe_interval_s
        )

    async def _can_chain(self, force: bool) -> None:
        await self._guarded("can_adapter", self._provider.check_can_adapter)
        interface = await self._guarded("can_interface", self._provider.check_can_interface)
        if interface is not CheckStatus.PASS:
            self._skip("can_state", "Skipped: the CAN interface is not available")
            state = CheckStatus.SKIPPED
        else:
            state = await self._guarded("can_state", self._provider.check_can_state)

        if not self._provider.requires_can_bus:
            # Virtual providers (MuJoCo) have no CAN bus; motor probing runs
            # against the simulation engine directly.
            pass
        elif state is not CheckStatus.PASS:
            reason = "Skipped: the CAN interface is not operational"
            self._skip("motor_discovery", reason)
            self._skip("motor_communication", reason)
            self._motors = []
            self._last_motor_probe = None  # probe again as soon as the bus is back
            return
        if not self._probe_due(self._last_motor_probe, force):
            return

        started = time.monotonic()
        try:
            probe = await asyncio.wait_for(self._provider.probe_motors(), PROBE_TIMEOUT_S)
        except Exception as exc:
            failure = self._failure("Motor probe", exc)
            probe = MotorProbe(discovery=failure, communication=failure)
        duration = time.monotonic() - started
        self._last_motor_probe = time.monotonic()
        self._motors = probe.motors
        self._record("motor_discovery", probe.discovery, duration)
        self._record("motor_communication", probe.communication, duration)

    async def _leader_chain(self, force: bool) -> None:
        device = await self._guarded("leader_device", self._provider.check_leader_device)
        if device is not CheckStatus.PASS:
            self._skip("leader_streaming", "Skipped: the KER device is not available")
            self._last_leader_probe = None
            return
        if not self._probe_due(self._last_leader_probe, force):
            return
        await self._guarded("leader_streaming", self._provider.probe_leader_streaming, timeout=PROBE_TIMEOUT_S)
        self._last_leader_probe = time.monotonic()

    # -- bookkeeping ----------------------------------------------------

    @staticmethod
    def _failure(what: str, exc: BaseException) -> CheckOutcome:
        if isinstance(exc, asyncio.TimeoutError):
            return CheckOutcome.fail(f"{what} timed out", error="timeout")
        log.error("check raised", extra={"check": what, "error": repr(exc)})
        return CheckOutcome.fail(f"{what} failed unexpectedly", error=f"{type(exc).__name__}: {exc}")

    async def _guarded(
        self, check_id: str, check: Callable[[], Awaitable[CheckOutcome]], *, timeout: float | None = None
    ) -> CheckStatus:
        started = time.monotonic()
        try:
            outcome = await asyncio.wait_for(check(), timeout or self._settings.command_timeout_s + 2.0)
        except Exception as exc:
            outcome = self._failure(CHECK_LABELS[check_id], exc)
        self._record(check_id, outcome, time.monotonic() - started)
        return outcome.status

    def _record(self, check_id: str, outcome: CheckOutcome, duration_s: float) -> None:
        previous = self._checks[check_id]
        now = _now()
        if previous.status is not outcome.status and previous.status is not CheckStatus.PENDING:
            log.info(
                "check changed",
                extra={"check": check_id, "previous": previous.status, "current": outcome.status,
                       "check_message": outcome.message, "simulated": self._provider.simulated},
            )
        self._checks[check_id] = CheckReport(
            id=check_id,
            label=previous.label,
            status=outcome.status,
            message=outcome.message,
            error=outcome.error,
            hint=outcome.hint,
            simulated=self._provider.simulated,
            checked_at=now,
            last_success_at=now if outcome.status is CheckStatus.PASS else previous.last_success_at,
            duration_ms=round(duration_s * 1000, 1),
            details=outcome.details,
        )

    def _skip(self, check_id: str, reason: str) -> None:
        self._record(check_id, CheckOutcome(CheckStatus.SKIPPED, reason), 0.0)

    def _build_snapshot(self) -> Snapshot:
        provider, settings = self._provider, self._settings
        expected = list(settings.expected_motor_ids)
        checks = self._checks
        detected = [m.id for m in self._motors if m.detected]
        responding = [m.id for m in self._motors if m.responding]
        communication = checks["motor_communication"].status

        if not self._started:
            connection = ConnectionState.UNKNOWN
        else:
            connection = provider.robot_connection(checks, len(responding), len(expected))
            if connection is None:
                connection = derive_robot_connection(checks, len(responding), len(expected))

        status = HardwareStatus(
            mode=settings.mode,
            simulated=provider.simulated,
            provider=provider.name,
            robot=RobotStatus(
                name=ROBOT_NAME,
                type=settings.robot,
                connection=connection,
                can_interface=settings.can_interface,
                motors=MotorSummary(
                    expected=len(expected),
                    detected=len(detected),
                    responding_count=len(responding),
                    responding=(
                        None if communication in (CheckStatus.PENDING, CheckStatus.UNKNOWN)
                        else communication is CheckStatus.PASS and len(responding) == len(expected)
                    ),
                    missing_ids=[i for i in expected if i not in detected] if self._motors else [],
                ),
                calibrated=self._calibrated,
                enabled=self._enabled,
                operational=self._operational,
                calibration_state=self._calibration_state,
            ),
            leader=LeaderStatus(
                type=settings.leader,
                connected=_as_bool(checks["leader_device"].status),
                streaming=_as_bool(checks["leader_streaming"].status),
            ),
            cameras=CameraStatus(
                right=_as_bool(checks["camera_right"].status),
                left=_as_bool(checks["camera_left"].status),
            ),
            cycle=self._cycle,
            updated_at=self._updated_at,
        )
        diagnostics = HardwareDiagnostics(
            mode=settings.mode,
            simulated=provider.simulated,
            provider=provider.name,
            robot_connection=connection,
            checks=[checks[check_id] for check_id in CHECK_LABELS],
            motors=[
                MotorState(
                    joint=JOINT_NAMES.get(m.id, f"ID {m.id}"),
                    last_feedback_at=self._updated_at if m.responding else None,
                    source=TelemetrySource.SIMULATED if provider.simulated else TelemetrySource.PHYSICAL,
                    **m.__dict__,
                )
                for m in self._motors
            ],
            tools=provider.tools(),
            cycle=self._cycle,
            updated_at=self._updated_at,
        )
        return Snapshot(version=self._cycle, status=status, diagnostics=diagnostics)
