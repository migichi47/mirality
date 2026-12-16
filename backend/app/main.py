import time
from contextlib import asynccontextmanager

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

from app import __version__
from app.api import hardware, health, ker as ker_api, leaders as leaders_api, robot, simulation
from app.core.config import Settings, load_settings
from app.core.logging import configure_logging, get_logger
from app.hardware.base import HardwareProvider
from app.ker.service import KERService
from app.leaders.manager import LeaderManager
from app.services.hardware_manager import HardwareManager
from app.services.process_manager import ProcessManager

log = get_logger("app")


def create_app(
    settings: Settings | None = None,
    *,
    provider: HardwareProvider | None = None,
    processes: ProcessManager | None = None,
    ker: KERService | None = None,
    leaders: LeaderManager | None = None,
) -> FastAPI:
    settings = settings or load_settings()
    configure_logging(settings.log_level, settings.log_format)
    manager = HardwareManager(settings, provider=provider, processes=processes, ker=ker)
    if leaders is None:
        leaders = LeaderManager(settings, manager)
        from app.leaders.ker_adapter import KerLeaderAdapter
        from app.leaders.phone.service import PhoneLeaderProvider

        leaders.register(PhoneLeaderProvider(settings))
        leaders.register(KerLeaderAdapter(manager.ker))

    @asynccontextmanager
    async def lifespan(app: FastAPI):
        log.info(
            "mirality core starting",
            extra={"version": __version__, "mode": settings.mode.value, "simulated": manager.provider.simulated},
        )
        if manager.provider.simulated:
            log.warning("SIMULATION MODE: all hardware status is synthetic, no physical robot is being observed")
        await manager.start()
        try:
            yield
        finally:
            await manager.stop()
            await leaders.aclose()
            log.info("mirality core stopped")

    app = FastAPI(
        title="Mirality Core",
        version=__version__,
        description="Local backend service for OpenArm 2.0 hardware connection monitoring.",
        lifespan=lifespan,
    )
    app.state.hardware = manager
    app.state.leaders = leaders
    app.state.started_monotonic = time.monotonic()
    app.add_middleware(
        CORSMiddleware,
        allow_origins=list(settings.cors_origins),
        allow_methods=["GET", "POST", "DELETE"],
        allow_headers=["Content-Type"],
    )
    app.include_router(health.router)
    app.include_router(hardware.router)
    app.include_router(hardware.ws_router)
    app.include_router(robot.router)
    app.include_router(simulation.router)
    app.include_router(simulation.ws_router)
    app.include_router(ker_api.router)
    app.include_router(ker_api.ws_router)
    app.include_router(leaders_api.router)
    app.include_router(leaders_api.ws_router)
    return app
