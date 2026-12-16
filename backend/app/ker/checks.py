"""Read-only KER checks: USB detection inside WSL and setup/dependency checks.

Everything here observes the machine the backend runs on. Nothing binds,
attaches or configures USB devices, and nothing runs with elevated
privileges — missing setup is reported with remediation hints.
"""

import os
import re
import sys
import time
from collections.abc import Callable, Sequence
from ctypes.util import find_library
from dataclasses import dataclass
from pathlib import Path
from typing import Protocol

from app.hardware.base import CheckOutcome
from app.services.process_manager import CommandResult, ExecutableNotFound

KER_CLI = "openarm-ker-cli"
LSUSB = "lsusb"

KER_USB_VENDOR = "303a"
KER_USB_PRODUCT = "4002"
KER_USB_ID = f"{KER_USB_VENDOR}:{KER_USB_PRODUCT}"
KER_EXPECTED_FIRMWARE = "v1.0.0"
USB_ROOT_HUB_VENDOR = "1d6b"

# Documented udev rule (openarm_ker README): grants world access to the M5Stack
# in USB vendor mode so libusb can open it without root.
UDEV_RULE_VENDOR_RE = 'ATTRS{idVendor}=="303a"'
UDEV_RULE_PATH = "/etc/udev/rules.d/99-m5stack.rules"

LSUSB_ID_RE = re.compile(r"ID\s+([0-9a-fA-F]{4}):([0-9a-fA-F]{4})")

USBIPD_HINT = (
    "Windows must pass the KER through to WSL: install usbipd-win on Windows, then in an "
    "administrator PowerShell `usbipd list`, `usbipd bind --busid <BUSID>` and "
    "`usbipd attach --wsl --busid <BUSID>`. Verify inside WSL with `lsusb`."
)
UDEV_HINT = (
    f"Install the documented udev rule, then replug or re-attach the KER: "
    f"`echo 'SUBSYSTEM==\"usb\", ATTRS{{idVendor}}==\"303a\", MODE=\"0666\"' | "
    f"sudo tee {UDEV_RULE_PATH}` and `sudo udevadm control --reload-rules && sudo udevadm trigger`."
)


class CommandRunner(Protocol):
    def available(self, executable: str) -> bool: ...

    async def run(
        self, argv: Sequence[str], *, timeout: float, interrupt_on_timeout: bool = False
    ) -> CommandResult: ...


def _read(path: Path) -> str | None:
    try:
        return path.read_text().strip()
    except OSError:
        return None


def _tail(text: str, lines: int = 6) -> str:
    return "\n".join(text.strip().splitlines()[-lines:])


@dataclass(frozen=True)
class KerUsbDevice:
    vendor: str
    product: str
    name: str
    sysfs_name: str
    busnum: int | None = None
    devnum: int | None = None
    dev_node: str | None = None
    readable: bool | None = None
    writable: bool | None = None

    @property
    def usb_id(self) -> str:
        return f"{self.vendor}:{self.product}"

    @property
    def accessible(self) -> bool | None:
        if self.readable is None or self.writable is None:
            return None
        return self.readable and self.writable


@dataclass(frozen=True)
class KerDetection:
    """Result of one USB detection pass."""

    platform_linux: bool
    usb_bus_visible: bool | None          # /sys/bus/usb/devices readable
    lsusb_available: bool
    lsusb_ran: bool
    lsusb_saw_device: bool | None
    device: KerUsbDevice | None
    other_m5stack_id: str | None          # a 303a device that is not the KER (e.g. flash mode)
    attached_usb_ids: tuple[str, ...] = ()
    error: str | None = None


class KERDeviceDetector:
    """Detects the KER USB device inside the Linux (WSL) environment."""

    def __init__(
        self,
        runner: CommandRunner,
        *,
        sysfs_root: Path = Path("/sys"),
        dev_root: Path = Path("/dev"),
        platform: str = sys.platform,
        command_timeout_s: float = 5.0,
    ) -> None:
        self._runner = runner
        self._sysfs = sysfs_root
        self._dev = dev_root
        self._is_linux = platform.startswith("linux")
        self._timeout = command_timeout_s

    def _usb_devices(self) -> list[tuple[str, str, str, str]] | None:
        """Return (sysfs_name, vendor, product, name) tuples, or None if no USB bus."""
        root = self._sysfs / "bus" / "usb" / "devices"
        if not root.is_dir():
            return None
        devices = []
        for entry in sorted(root.iterdir()):
            vendor, product = _read(entry / "idVendor"), _read(entry / "idProduct")
            if vendor and product:
                devices.append((entry.name, vendor.lower(), product.lower(), _read(entry / "product") or ""))
        return devices

    def _device_node(
        self, sysfs_name: str
    ) -> tuple[int | None, int | None, str | None, bool | None, bool | None]:
        """Map a sysfs USB entry to /dev/bus/usb/BBB/DDD and probe permissions."""
        entry = self._sysfs / "bus" / "usb" / "devices" / sysfs_name
        busnum, devnum = _read(entry / "busnum"), _read(entry / "devnum")
        if not busnum or not devnum or not busnum.isdigit() or not devnum.isdigit():
            return None, None, None, None, None
        node = self._dev / "bus" / "usb" / busnum.zfill(3) / devnum.zfill(3)
        bus, dev = int(busnum), int(devnum)
        if not node.exists():
            return bus, dev, f"/dev/bus/usb/{busnum.zfill(3)}/{devnum.zfill(3)}", None, None
        return bus, dev, str(node), os.access(node, os.R_OK), os.access(node, os.W_OK)

    async def _lsusb_ids(self) -> tuple[set[str] | None, str | None]:
        """Run `lsusb` and return the set of attached IDs, or (None, error)."""
        try:
            result = await self._runner.run([LSUSB], timeout=self._timeout)
        except ExecutableNotFound:
            return None, "lsusb is not installed"
        if result.timed_out:
            return None, "lsusb timed out"
        if result.exit_code != 0:
            return None, _tail(result.stderr) or f"lsusb exited with {result.exit_code}"
        return {m.group(0).removeprefix("ID ").lower() for m in LSUSB_ID_RE.finditer(result.stdout)}, None

    async def detect(self, *, run_lsusb: bool = True) -> KerDetection:
        """One detection pass. ``run_lsusb=False`` skips spawning lsusb (fast path)."""
        if not self._is_linux:
            return KerDetection(
                platform_linux=False, usb_bus_visible=None, lsusb_available=False,
                lsusb_ran=False, lsusb_saw_device=None, device=None, other_m5stack_id=None,
                error="unsupported platform",
            )

        lsusb_available = self._runner.available(LSUSB)
        lsusb_saw: bool | None = None
        lsusb_error: str | None = None
        if run_lsusb and lsusb_available:
            ids, lsusb_error = await self._lsusb_ids()
            if ids is not None:
                lsusb_saw = KER_USB_ID in ids

        devices = self._usb_devices()
        if devices is None:
            return KerDetection(
                platform_linux=True, usb_bus_visible=False,
                lsusb_available=lsusb_available, lsusb_ran=run_lsusb and lsusb_available,
                lsusb_saw_device=lsusb_saw, device=None, other_m5stack_id=None,
                error="/sys/bus/usb/devices does not exist",
            )

        device: KerUsbDevice | None = None
        other: str | None = None
        for sysfs_name, vendor, product, name in devices:
            if vendor != KER_USB_VENDOR:
                continue
            if product == KER_USB_PRODUCT:
                bus, dev, node, readable, writable = self._device_node(sysfs_name)
                device = KerUsbDevice(
                    vendor=vendor, product=product, name=name, sysfs_name=sysfs_name,
                    busnum=bus, devnum=dev,
                    dev_node=node, readable=readable, writable=writable,
                )
            elif other is None:
                other = f"{vendor}:{product}"

        return KerDetection(
            platform_linux=True, usb_bus_visible=True,
            lsusb_available=lsusb_available, lsusb_ran=run_lsusb and lsusb_available,
            lsusb_saw_device=lsusb_saw, device=device, other_m5stack_id=other,
            attached_usb_ids=tuple(f"{v}:{p}" for _, v, p, _ in devices if v != USB_ROOT_HUB_VENDOR),
            error=lsusb_error,
        )


class KERDependencyChecker:
    """Software/setup prerequisites for talking to the KER.

    All checks are read-only. Anything that needs administrator privileges
    (udev reload, package installs, usbipd binding) is reported as a hint,
    never executed.
    """

    def __init__(
        self,
        runner: CommandRunner,
        detector: KERDeviceDetector,
        *,
        udev_dirs: Sequence[Path] = (Path("/etc/udev/rules.d"), Path("/usr/lib/udev/rules.d")),
        include_roots: Sequence[Path] = (Path("/usr/include"), Path("/usr/local/include")),
        libusb_library_present: Callable[[], bool] | None = None,
        platform: str = sys.platform,
        python_version: tuple[int, int] = sys.version_info[:2],
    ) -> None:
        self._runner = runner
        self._detector = detector
        self._udev_dirs = list(udev_dirs)
        self._include_roots = list(include_roots)
        self._libusb_library_present = libusb_library_present or (
            lambda: find_library("usb-1.0") is not None
        )
        self._is_linux = platform.startswith("linux")
        self._python_version = python_version

    # -- individual checks ------------------------------------------------

    def check_platform(self) -> CheckOutcome:
        if self._is_linux:
            return CheckOutcome.ok("Backend is running on Linux (WSL2 expected)", platform="linux")
        return CheckOutcome.fail(
            "KER checks require Linux; this backend is not running inside WSL2",
            error="unsupported platform",
            hint="Start Mirality Core inside WSL2 Ubuntu 22.04 (see backend/README.md).",
        )

    def check_lsusb(self) -> CheckOutcome:
        if not self._is_linux:
            return CheckOutcome.unknown("Cannot check lsusb on a non-Linux platform")
        if self._runner.available(LSUSB):
            return CheckOutcome.ok("lsusb is installed", executable=LSUSB)
        return CheckOutcome.fail(
            "lsusb is not installed; USB enumeration cannot be verified from user space",
            error="executable not found", hint="sudo apt install -y usbutils",
        )

    def check_usb_enumeration(self) -> CheckOutcome:
        if not self._is_linux:
            return CheckOutcome.unknown("Cannot inspect the USB bus on a non-Linux platform")
        devices = self._detector._usb_devices()
        if devices is None:
            return CheckOutcome.fail(
                "No USB bus is visible to Linux; USB passthrough is not active",
                error="/sys/bus/usb/devices does not exist", hint=USBIPD_HINT,
            )
        return CheckOutcome.ok(f"USB enumeration is accessible ({len(devices)} device entries)")

    def check_libusb(self) -> CheckOutcome:
        if not self._is_linux:
            return CheckOutcome.unknown("Cannot check libusb on a non-Linux platform")
        headers = [root / "libusb-1.0" / "libusb.h" for root in self._include_roots]
        header = next((p for p in headers if p.exists()), None)
        library = self._libusb_library_present()
        if header is not None and library:
            return CheckOutcome.ok("libusb-1.0 is installed (runtime library and dev headers)", header=str(header))
        missing = []
        if not library:
            missing.append("runtime library libusb-1.0.so.0")
        if header is None:
            missing.append("development headers")
        return CheckOutcome.fail(
            f"libusb-1.0 is incomplete: missing {', '.join(missing)}",
            error="libusb-1.0-0-dev not installed", hint="sudo apt install -y libusb-1.0-0-dev",
        )

    def check_ker_cli(self) -> CheckOutcome:
        if not self._is_linux:
            return CheckOutcome.unknown("Cannot check the KER CLI on a non-Linux platform")
        if self._runner.available(KER_CLI):
            return CheckOutcome.ok("openarm-ker-cli is installed", executable=KER_CLI)
        return CheckOutcome.fail(
            "openarm-ker-cli is not installed; ping and streaming cannot run",
            error="executable not found",
            hint="Install the data-collection environment, then `uv pip install openarm_ker` "
            "(docs: docs.openarm.dev/tutorial/data-collection-ker).",
        )

    def check_python_environment(self) -> CheckOutcome:
        major, minor = self._python_version
        ok = (major, minor) >= (3, 11)  # openarm_ker requires Python >= 3.11
        outcome = CheckOutcome.ok if ok else CheckOutcome.fail
        return outcome(
            f"Backend Python is {major}.{minor} (openarm_ker needs >= 3.11)",
            python=f"{major}.{minor}",
        )

    def _udev_rules(self) -> list[tuple[Path, str]]:
        """All non-comment rules mentioning the M5Stack vendor id, as (file, line)."""
        found = []
        for directory in self._udev_dirs:
            if not directory.is_dir():
                continue
            for rules_file in sorted(directory.glob("*.rules")):
                try:
                    lines = rules_file.read_text().splitlines()
                except OSError:
                    continue
                for line in lines:
                    stripped = line.strip()
                    if stripped and not stripped.startswith("#") and UDEV_RULE_VENDOR_RE in stripped:
                        found.append((rules_file, stripped))
        return found

    def check_udev_rule(self) -> CheckOutcome:
        if not self._is_linux:
            return CheckOutcome.unknown("Cannot check udev rules on a non-Linux platform")
        rules = self._udev_rules()
        if not rules:
            return CheckOutcome.fail(
                f"No udev rule for the KER (idVendor 303a) found; unprivileged USB access will fail",
                error=f"no rule mentioning {UDEV_RULE_VENDOR_RE} under /etc/udev/rules.d",
                hint=UDEV_HINT,
            )
        with_mode = [f for f, line in rules if 'MODE="0666"' in line]
        if with_mode:
            return CheckOutcome.ok(
                f"udev rule for idVendor 303a is installed ({with_mode[0].name})",
                rule_file=str(with_mode[0]), rule=next(l for f, l in rules if f == with_mode[0]),
            )
        return CheckOutcome.unknown(
            f"A udev rule for idVendor 303a exists ({rules[0][0].name}) but does not set MODE=\"0666\"",
            rule_file=str(rules[0][0]), rule=rules[0][1], hint=UDEV_HINT,
        )

    # -- aggregate ---------------------------------------------------------

    async def check_all(self) -> list[tuple[str, str, CheckOutcome, float]]:
        """(check_id, label, outcome, duration_ms) for every KER prerequisite check."""
        def timed(fn: Callable[[], CheckOutcome]) -> tuple[CheckOutcome, float]:
            started = time.monotonic()
            outcome = fn()
            return outcome, (time.monotonic() - started) * 1000

        plan: list[tuple[str, str, Callable[[], CheckOutcome]]] = [
            ("platform", "Linux runtime (WSL2)", self.check_platform),
            ("lsusb", "lsusb tool", self.check_lsusb),
            ("usb_enumeration", "USB enumeration", self.check_usb_enumeration),
            ("libusb", "libusb-1.0-0-dev", self.check_libusb),
            ("ker_cli", "openarm-ker-cli", self.check_ker_cli),
            ("python_env", "Python environment", self.check_python_environment),
            ("udev_rule", "M5Stack udev rule", self.check_udev_rule),
        ]
        checks: list[tuple[str, str, CheckOutcome, float]] = []
        for check_id, label, fn in plan:
            outcome, ms = timed(fn)
            checks.append((check_id, label, outcome, round(ms, 1)))
        if self._is_linux:
            started = time.monotonic()
            detection = await self._detector.detect(run_lsusb=True)
            device = detection.device
            if device is None:
                outcome = CheckOutcome.unknown(
                    "Cannot check device permissions: the KER is not attached to WSL",
                    hint=USBIPD_HINT,
                )
            elif device.accessible is True:
                outcome = CheckOutcome.ok(
                    f"The KER device node is readable and writable ({device.dev_node})",
                    dev_node=device.dev_node,
                )
            elif device.accessible is None:
                outcome = CheckOutcome.unknown(
                    "The KER is attached but no /dev/bus/usb node was found for it",
                    dev_node=device.dev_node,
                )
            else:
                outcome = CheckOutcome.fail(
                    f"The current process cannot read/write the KER device node ({device.dev_node})",
                    error="permission denied", hint=UDEV_HINT,
                )
            checks.append(
                ("device_permissions", "USB device permissions", outcome,
                 round((time.monotonic() - started) * 1000, 1))
            )
        return checks
