"""Owns the hardware provider, the process manager and the connection monitor."""

from app.core.config import ROBOT_NAME, Settings
from app.core.logging import get_logger
from app.hardware.base import HardwareProvider
from app.hardware.mock_provider import MockHardwareProvider
from app.hardware.mujoco_provider import MujocoSimulationProvider
from app.hardware.openarm_provider import APPROVED_EXECUTABLES, OpenArmHardwareProvider
from app.ker.service import KERService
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


class HardwareManager:
    def __init__(
        self,
        settings: Settings,
        *,
        provider: HardwareProvider | None = None,
        processes: ProcessManager | None = None,
        ker: KERService | None = None,
    ) -> None:
        self.settings = settings
        self.processes = processes or ProcessManager(APPROVED_EXECUTABLES)
        # The KER service inspects the real machine in every mode; it never
        # fabricates a physical device, so simulation stays unaffected.
        self.ker = ker or KERService(settings, self.processes)
        self.provider = provider or build_provider(settings, self.processes, ker=self.ker)
        if self.provider.simulated != settings.simulated:
            raise RuntimeError(
                f"provider {self.provider.name!r} does not match MIRALITY_MODE={settings.mode.value}"
            )
        self.monitor = ConnectionMonitor(self.provider, settings)
        self.telemetry = TelemetryService(self.provider, self.monitor, settings)

    async def start(self) -> None:
        log.info(
            "hardware manager starting",
            extra={"mode": self.settings.mode.value, "provider": self.provider.name,
                   "can_interface": self.settings.can_interface},
        )
        await self.monitor.start()
        await self.telemetry.start()
        await self.ker.start()

    async def stop(self) -> None:
        await self.ker.aclose()
        await self.telemetry.stop()
        await self.monitor.stop()
        await self.provider.aclose()
        await self.processes.shutdown()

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
            camera_devices={"right": settings.camera_right_device, "left": settings.camera_left_device},
            sim_scenario=settings.sim_scenario if self.provider.simulated else None,
            telemetry_hz=settings.telemetry_hz,
        )
