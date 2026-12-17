"""Owns the hardware provider, the process manager and the connection monitor."""

from collections.abc import Callable

from app.cameras.service import CAMERA_EXECUTABLES, CameraService
from app.core.config import ROBOT_NAME, Settings
from app.core.logging import get_logger
from app.hardware.base import HardwareProvider
from app.hardware.mock_provider import MockHardwareProvider
from app.hardware.mujoco_provider import MujocoSimulationProvider
from app.hardware.openarm_provider import APPROVED_EXECUTABLES, OpenArmHardwareProvider
from app.ker.service import KERService
import asyncio
from datetime import datetime, timezone

from app.schemas.common import Mode
from app.schemas.hardware import HardwareConfig
from app.services.connection_monitor import ConnectionMonitor, Snapshot
from app.services.process_manager import ProcessManager
from app.services.telemetry_service import TelemetryService

log = get_logger("hardware")


def build_provider(settings: Settings, processes: ProcessManager, ker: KERService | None = None) -> HardwareProvider:
    """Pick the provider for the requested mode.

    There is intentionally no fallback: hardware mode always gets the real
    provider, mujoco mode always gets the physics simulation, and missing
    hardware or a failed engine is reported, not masked.
    """
    if settings.mode is Mode.SIMULATION:
        return MockHardwareProvider(settings)
    if settings.mode is Mode.MUJOCO:
        return MujocoSimulationProvider(settings)
    return OpenArmHardwareProvider(
        settings, processes,
        ker_stream_observer=ker.monitor_stream_outcome if ker is not None else None,
    )


ProviderFactory = Callable[[Settings, ProcessManager, KERService], HardwareProvider]


class HardwareManager:
    def __init__(
        self,
        settings: Settings,
        *,
        provider: HardwareProvider | None = None,
        processes: ProcessManager | None = None,
        ker: KERService | None = None,
        cameras: CameraService | None = None,
        provider_factories: dict[Mode, ProviderFactory] | None = None,
    ) -> None:
        self.settings = settings
        self.startup_mode = settings.mode
        self.processes = processes or ProcessManager((*APPROVED_EXECUTABLES, *CAMERA_EXECUTABLES))
        # The KER service inspects the real machine in every mode; it never
        # fabricates a physical device, so simulation stays unaffected.
        self.ker = ker or KERService(settings, self.processes)
        self.cameras = cameras or CameraService(
            settings, runner=self.processes, virtual_pose_source=self._virtual_arm_pose,
        )
        self._provider_factories = provider_factories or {}
        self._started = False
        self._switching = False
        self._switch_error: str | None = None
        self._last_switch_at: datetime | None = None
        self._mode_lock = asyncio.Lock()

        self.provider = provider or self._provider_for(settings)
        self._check_provider_mode(self.provider, settings)
        self.monitor = ConnectionMonitor(self.provider, settings)
        self.telemetry = TelemetryService(self.provider, self.monitor, settings, cameras=self.cameras)

    @property
    def switching(self) -> bool:
        return self._switching

    @property
    def switch_error(self) -> str | None:
        return self._switch_error

    @property
    def last_switch_at(self) -> datetime | None:
        return self._last_switch_at

    def _provider_for(self, settings: Settings) -> HardwareProvider:
        factory = self._provider_factories.get(settings.mode)
        if factory is not None:
            return factory(settings, self.processes, self.ker)
        return build_provider(settings, self.processes, ker=self.ker)

    @staticmethod
    def _check_provider_mode(provider: HardwareProvider, settings: Settings) -> None:
        if provider.simulated != settings.simulated:
            raise RuntimeError(
                f"provider {provider.name!r} does not match MIRALITY_MODE={settings.mode.value}"
            )

    async def _start_provider_stack(self) -> None:
        await self.monitor.start()
        await self.telemetry.start()

    async def _stop_provider_stack(self) -> None:
        await self.telemetry.stop()
        await self.monitor.stop()
        await self.provider.aclose()

    async def start(self) -> None:
        if self._started:
            return
        self._started = True
        log.info(
            "hardware manager starting",
            extra={"mode": self.settings.mode.value, "provider": self.provider.name,
                   "can_interface": self.settings.can_interface},
        )
        await self._start_provider_stack()
        await self.ker.start()

    async def stop(self) -> None:
        self._started = False
        await self.ker.aclose()
        await self._stop_provider_stack()
        await self.cameras.aclose()
        await self.processes.shutdown()

    async def set_mode(self, mode: Mode) -> None:
        """Switch the live provider between MuJoCo and physical observation.

        The old provider is stopped before the new one opens resources, so the
        read-only CAN observer never has two owners. KER monitoring is left
        running because it is a separate device subsystem.
        """
        if mode is Mode.SIMULATION:
            raise ValueError("runtime mode selection supports 'mujoco' or 'hardware'")
        async with self._mode_lock:
            if mode is self.settings.mode:
                return
            self._switching = True
            self._switch_error = None
            new_provider: HardwareProvider | None = None
            try:
                new_settings = self.settings.model_copy(update={"mode": mode})
                new_provider = self._provider_for(new_settings)
                self._check_provider_mode(new_provider, new_settings)
                new_monitor = ConnectionMonitor(new_provider, new_settings)
                new_telemetry = TelemetryService(
                    new_provider, new_monitor, new_settings, cameras=self.cameras,
                )
                await self._stop_provider_stack()
                self.settings = new_settings
                self.cameras.settings = new_settings
                self.provider = new_provider
                self.monitor = new_monitor
                self.telemetry = new_telemetry
                if self._started:
                    await self._start_provider_stack()
                self._last_switch_at = datetime.now(timezone.utc)
                log.info(
                    "operating mode switched",
                    extra={"mode": mode.value, "provider": new_provider.name},
                )
            except Exception as exc:
                self._switch_error = f"{type(exc).__name__}: {exc}"
                log.exception("operating mode switch failed", extra={"mode": mode.value})
                if new_provider is not None:
                    await new_provider.aclose()
                raise
            finally:
                self._switching = False

    def _virtual_arm_pose(self) -> tuple[float, ...] | None:
        """J1..J8 positions for the virtual arm camera, in any mode.

        Reads the latest telemetry snapshot: live physics in mujoco mode,
        measured CAN feedback in hardware mode, synthetic telemetry in
        simulation mode.
        """
        telemetry = self.telemetry.latest
        if telemetry is None:
            return None
        positions = {
            motor.id: motor.position_rad
            for motor in telemetry.motors
            if 1 <= motor.id <= 8 and motor.position_rad is not None
        }
        if len(positions) != 8:
            return None
        return tuple(positions[motor_id] for motor_id in sorted(positions))

    @property
    def snapshot(self) -> Snapshot:
        return self.monitor.snapshot

    async def refresh(self) -> Snapshot:
        """Run one cycle now, including the rate-limited probes."""
        return await self.monitor.run_cycle(force_probes=True)

    def config(self) -> HardwareConfig:
        settings = self.settings
        return HardwareConfig(
            mode=settings.mode,
            simulated=self.provider.simulated,
            provider=self.provider.name,
            robot_name=ROBOT_NAME,
            robot_type=settings.robot,
            leader_type=settings.leader,
            can_interface=settings.can_interface,
            expected_motor_ids=list(settings.expected_motor_ids),
            check_interval_s=settings.check_interval_s,
            probe_interval_s=settings.probe_interval_s,
            active_probes=settings.active_probes,
            camera_devices={
                key: value
                for key, value in {
                    "right": settings.camera_right_device,
                    "left": settings.camera_left_device,
                    "head_stereo": settings.camera_head_stereo_device,
                    "ceiling": settings.camera_ceiling_device,
                }.items()
                if value is not None
            },
            sim_scenario=settings.sim_scenario if self.provider.simulated else None,
            telemetry_hz=settings.telemetry_hz,
        )
