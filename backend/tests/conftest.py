from collections.abc import Sequence
from pathlib import Path

import pytest

from app.core.config import Settings, load_settings
from app.services.process_manager import CommandResult, ExecutableNotFound


@pytest.fixture
def anyio_backend() -> str:
    return "asyncio"


@pytest.fixture
def sim_settings() -> Settings:
    return load_settings({"MIRALITY_MODE": "simulation", "HARDWARE_CHECK_INTERVAL": "0.2"})


@pytest.fixture
def hw_settings() -> Settings:
    return load_settings({"MIRALITY_MODE": "hardware", "HARDWARE_CHECK_INTERVAL": "0.2"})


class FakeRunner:
    """Stands in for ProcessManager: canned results per executable, records every argv."""

    def __init__(self, results: dict[str, CommandResult] | None = None) -> None:
        self.results = results or {}
        self.calls: list[tuple[str, ...]] = []

    def available(self, executable: str) -> bool:
        return executable in self.results

    async def run(self, argv: Sequence[str], *, timeout: float, interrupt_on_timeout: bool = False) -> CommandResult:
        self.calls.append(tuple(argv))
        if argv[0] not in self.results:
            raise ExecutableNotFound(f"{argv[0]!r} was not found on this system")
        return self.results[argv[0]]


def result(stdout: str = "", stderr: str = "", exit_code: int | None = 0, timed_out: bool = False) -> CommandResult:
    return CommandResult(
        argv=(), exit_code=exit_code, stdout=stdout, stderr=stderr, timed_out=timed_out, duration_s=0.01
    )


def make_usb_device(sysfs: Path, name: str, vendor: str, product: str, label: str = "") -> Path:
    device = sysfs / "bus" / "usb" / "devices" / name
    device.mkdir(parents=True)
    (device / "idVendor").write_text(vendor + "\n")
    (device / "idProduct").write_text(product + "\n")
    if label:
        (device / "product").write_text(label + "\n")
    return device


def make_can_interface(sysfs: Path, iface: str = "can0", link_type: str = "280") -> Path:
    net = sysfs / "class" / "net" / iface
    net.mkdir(parents=True)
    (net / "type").write_text(link_type + "\n")
    return net
