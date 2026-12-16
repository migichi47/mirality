"""Read-only observation of a physical OpenArm 2.0 + KER + in-gripper cameras.

STATUS: written against the OpenArm sources and docs, NOT yet exercised
against physical hardware. Every check reports what it actually observed; if
a tool, driver or device is missing the check says so and never passes.

Safety: this provider only runs commands that do not enable torque, move the
robot, or change motor/interface configuration.

  used      ip -details -json link show dev <iface>   (read interface state)
            openarm-can-cli -i <iface> show_param     (register read-back only)
            openarm-ker-cli stream                    (reads encoder frames)

  NOT used  openarm-can-cli monitor / diagnose. monitor enables torque;
            diagnose is avoided as a routine monitor even when its enable
            behavior is conditional. discover / can_configure reconfigure the
            interface with `sudo ip link set`.
            enable, set_zero, write_param, change_id, change_baud, clear_error.
"""

import asyncio
import json
import re
import stat
import sys
from collections.abc import Callable, Sequence
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Protocol

from app.core.config import Settings
from app.hardware.base import (
    CameraSide,
    CheckOutcome,
    HardwareProvider,
    MotorProbe,
    MotorReading,
    Readiness,
    TelemetrySnapshot,
)
from app.hardware.physical_can import CanObservation, ReadOnlyCanObserver
from app.ker.parser import parse_stream_line
from app.schemas.common import MeasurementState, TelemetrySource
from app.services.process_manager import CommandResult, ExecutableNotFound

IP = "ip"
LSUSB = "lsusb"
CAN_CLI = "openarm-can-cli"
KER_CLI = "openarm-ker-cli"
APPROVED_EXECUTABLES = (IP, LSUSB, CAN_CLI, KER_CLI)

# Subcommands this provider is allowed to pass to openarm-can-cli.
READ_ONLY_CAN_SUBCOMMANDS = frozenset({"show_param"})

ARPHRD_CAN = "280"
KER_USB_VENDOR = "303a"
KER_USB_PRODUCT = "4002"
USB_ROOT_HUB_VENDOR = "1d6b"

SHOW_PARAM_TIMEOUT_S = 20.0
KER_STREAM_WINDOW_S = 3.0

WSL_DOC = "backend/docs/wsl2-can.md"

_MOTOR_SECTION_RE = re.compile(r"MOTOR ID: 0x([0-9a-fA-F]+)")
_CTRL_MODE_RE = re.compile(r"^Control Mode\s.*?(\d+ \(\w+\))\s*$", re.MULTILINE)


class CommandRunner(Protocol):
    def available(self, executable: str) -> bool: ...

    async def run(
        self, argv: Sequence[str], *, timeout: float, interrupt_on_timeout: bool = False
    ) -> CommandResult: ...


@dataclass(frozen=True)
class UsbDevice:
    vendor: str
    product: str
    name: str

    @property
    def usb_id(self) -> str:
        return f"{self.vendor}:{self.product}"


def _read(path: Path) -> str | None:
    try:
        return path.read_text().strip()
    except OSError:
        return None


def _tail(text: str, lines: int = 6) -> str:
    return "\n".join(text.strip().splitlines()[-lines:])


def parse_show_param(stdout: str) -> dict[int, dict[str, object]]:
    """Parse `openarm-can-cli show_param` output into {motor_id: {...}}.

    Format taken from openarm_can setup/cli/commands/motor_read_param_commands.cpp:
    one block per motor headed by "MOTOR ID: 0x<id> (Response ID: 0x<id>)",
    followed by either "[!] NO RESPONSE FROM MOTOR" or a register table.
    """
    motors: dict[int, dict[str, object]] = {}
    matches = list(_MOTOR_SECTION_RE.finditer(stdout))
    for index, match in enumerate(matches):
        end = matches[index + 1].start() if index + 1 < len(matches) else len(stdout)
        section = stdout[match.end():end]
        responded = "NO RESPONSE FROM MOTOR" not in section and re.search(
            r"^Master ID\s", section, re.MULTILINE
        ) is not None
        mode = _CTRL_MODE_RE.search(section)
        motors[int(match.group(1), 16)] = {
            "responded": responded,
            "control_mode": mode.group(1) if mode and responded else None,
        }
    return motors


class OpenArmHardwareProvider(HardwareProvider):
    name = "openarm"
    simulated = False
    probes_are_cheap = False

    def __init__(
        self,
        settings: Settings,
        runner: CommandRunner,
        *,
        sysfs_root: Path = Path("/sys"),
        dev_root: Path = Path("/dev"),
        platform: str = sys.platform,
        require_char_device: bool = True,
        ker_stream_observer: Callable[[], CheckOutcome | None] | None = None,
        can_observer: ReadOnlyCanObserver | None = None,
    ) -> None:
        self._settings = settings
        self._runner = runner
        self._sysfs = sysfs_root
        self._dev = dev_root
        self._is_linux = platform.startswith("linux")
        self._require_char_device = require_char_device
        # When a managed `openarm-ker-cli stream` is running it holds the USB
        # device; the observer reports its state so the periodic probe does
        # not launch a second, conflicting stream process.
        self._ker_stream_observer = ker_stream_observer
        self._can_observer = can_observer or ReadOnlyCanObserver(
            settings.can_interface,
            active_refresh=settings.physical_can_active_refresh,
            sysfs_root=sysfs_root,
        )
        # read_telemetry() is called by one publisher loop, but REST startup
        # paths can overlap with it. Serialize access to the single CAN socket.
        self._telemetry_lock = asyncio.Lock()
        self._last_motors: list[MotorReading] = []
        self._last_motor_probe_at: datetime | None = None

    async def _poll_can_observer(self) -> CanObservation:
        if self._is_linux:
            async with self._telemetry_lock:
                await asyncio.to_thread(self._can_observer.poll)
        return self._can_observer.snapshot()

    @staticmethod
    def _axis_fresh(axis_feedback_at: datetime | None, now: datetime, stale_after_s: float) -> bool:
        return axis_feedback_at is not None and (now - axis_feedback_at).total_seconds() <= stale_after_s

    def _probe_from_can_observer(self, observation: CanObservation) -> MotorProbe | None:
        """Build motor communication checks from state feedback when available.

        Once the observer has evidence on the bus it owns motor communication
        probing, so the provider does not launch a second CLI reader. Without
        any state response the legacy one-shot register query remains a useful
        fallback diagnostic.
        """
        if not any(axis.frames for axis in observation.axes.values()):
            return None
        expected = list(self._settings.expected_motor_ids)
        now = datetime.now(timezone.utc)
        motors: list[MotorReading] = []
        for motor_id in expected:
            axis = observation.axes.get(motor_id)
            fresh = axis is not None and self._axis_fresh(
                axis.last_feedback_at, now, self._settings.physical_can_stale_after_s
            )
            motors.append(MotorReading(
                id=motor_id,
                detected=axis is not None and axis.frames > 0,
                responding=fresh,
                enabled=axis.enabled if axis else None,
                position_rad=axis.position_rad if axis else None,
                velocity_rad_s=axis.velocity_rad_s if axis else None,
                torque_nm=axis.torque_nm if axis else None,
                temperature_mos_c=axis.temperature_mos_c if axis else None,
                temperature_rotor_c=axis.temperature_rotor_c if axis else None,
                fault=axis.fault if axis else None,
            ))
        responding = [m.id for m in motors if m.responding]
        silent = [m.id for m in motors if not m.responding]
        details = {
            "method": "read-only CAN state feedback",
            "refresh_requests": observation.refresh_requests,
            "active_refresh": observation.active_refresh,
        }
        if silent:
            discovery = CheckOutcome.fail(
                f"{len(responding)}/{len(expected)} expected motors are reporting fresh state; silent IDs {silent}",
                detected_ids=responding, missing_ids=silent, **details,
            )
            communication = CheckOutcome.fail(
                f"{len(responding)}/{len(expected)} motors returned fresh state frames",
                responding_ids=responding, silent_ids=silent, error=observation.error, **details,
            )
        else:
            discovery = CheckOutcome.ok(
                f"All {len(expected)} expected motors are reporting state", detected_ids=responding, **details,
            )
            communication = CheckOutcome.ok(
                f"All {len(expected)} motors returned fresh read-only state frames", responding_ids=responding, **details,
            )
        self._last_motors = motors
        self._last_motor_probe_at = now
        return MotorProbe(discovery=discovery, communication=communication, motors=motors)

    # -- helpers --------------------------------------------------------

    def tools(self) -> dict[str, bool]:
        return {tool: self._runner.available(tool) for tool in APPROVED_EXECUTABLES}

    def _not_linux(self) -> CheckOutcome:
        return CheckOutcome.fail(
            "Real hardware mode requires Linux (WSL2 Ubuntu); this service is running on another OS",
            error="unsupported platform",
            hint="Start the backend inside WSL2 Ubuntu 22.04, or use MIRALITY_MODE=simulation.",
        )

    @property
    def _net_path(self) -> Path:
        return self._sysfs / "class" / "net" / self._settings.can_interface

    def _usb_devices(self) -> list[UsbDevice] | None:
        root = self._sysfs / "bus" / "usb" / "devices"
        if not root.is_dir():
            return None
        devices = []
        for entry in sorted(root.iterdir()):
            vendor, product = _read(entry / "idVendor"), _read(entry / "idProduct")
            if vendor and product:
                devices.append(UsbDevice(vendor.lower(), product.lower(), _read(entry / "product") or ""))
        return devices

    async def _run(self, argv: list[str], *, timeout: float, interrupt_on_timeout: bool = False) -> CommandResult:
        if argv[0] == CAN_CLI and not READ_ONLY_CAN_SUBCOMMANDS.intersection(argv[1:]):
            raise RuntimeError("refusing to run a non read-only openarm-can-cli command")
        return await self._runner.run(argv, timeout=timeout, interrupt_on_timeout=interrupt_on_timeout)

    # -- CAN ------------------------------------------------------------

    async def check_can_adapter(self) -> CheckOutcome:
        if not self._is_linux:
            return self._not_linux()
        iface = self._settings.can_interface
        device_link = self._net_path / "device"

        if device_link.exists():
            real = device_link.resolve()
            driver_link = device_link / "driver"
            driver = driver_link.resolve().name if driver_link.exists() else "unknown"
            for candidate in (real, *real.parents):
                vendor, product = _read(candidate / "idVendor"), _read(candidate / "idProduct")
                if vendor and product:
                    name = _read(candidate / "product") or "USB device"
                    return CheckOutcome.ok(
                        f"USB-to-CAN adapter {vendor}:{product} ({name}) backs {iface} (driver {driver})",
                        usb_id=f"{vendor}:{product}", product=name, driver=driver,
                    )
            return CheckOutcome.unknown(
                f"{iface} exists but is not backed by a USB device (driver {driver})", driver=driver,
            )
        if self._net_path.exists():
            return CheckOutcome.unknown(f"{iface} is a virtual interface; no USB-to-CAN adapter is involved")

        devices = self._usb_devices()
        attach_hint = (
            "Attach the adapter to WSL from Windows: `usbipd list`, `usbipd bind --busid <id>`, "
            f"`usbipd attach --wsl --busid <id>`. See {WSL_DOC}."
        )
        if devices is None:
            return CheckOutcome.fail(
                "No USB bus is visible to Linux, so no USB-to-CAN adapter can be attached",
                error="/sys/bus/usb/devices does not exist", hint=attach_hint,
            )
        configured = self._settings.can_adapter_usb_id
        if configured:
            if any(device.usb_id == configured for device in devices):
                return CheckOutcome.ok(
                    f"USB device {configured} is attached but has not created {iface}",
                    usb_id=configured,
                )
            return CheckOutcome.fail(f"USB device {configured} (CAN_ADAPTER_USB_ID) is not attached", hint=attach_hint)
        others = [device for device in devices if device.vendor != USB_ROOT_HUB_VENDOR]
        if not others:
            return CheckOutcome.fail("No USB devices are attached to this Linux environment", hint=attach_hint)
        return CheckOutcome.unknown(
            f"{len(others)} USB device(s) attached but none backs {iface}; the adapter cannot be identified",
            hint="Set CAN_ADAPTER_USB_ID=<vendor:product> so the adapter can be recognised before its driver binds.",
            attached=[device.usb_id for device in others],
        )

    async def check_can_interface(self) -> CheckOutcome:
        if not self._is_linux:
            return self._not_linux()
        iface = self._settings.can_interface
        if not self._net_path.exists():
            return CheckOutcome.fail(
                f"CAN interface {iface} does not exist",
                error=f"/sys/class/net/{iface} not found",
                hint=(
                    "The adapter is not attached or its SocketCAN driver is not loaded. "
                    f"Check `ip link show` and see {WSL_DOC}."
                ),
            )
        link_type = _read(self._net_path / "type")
        if link_type != ARPHRD_CAN:
            return CheckOutcome.fail(
                f"{iface} exists but is not a CAN interface", error=f"link type {link_type}, expected {ARPHRD_CAN}",
            )
        return CheckOutcome.ok(f"CAN interface {iface} is present", interface=iface)

    async def check_can_state(self) -> CheckOutcome:
        if not self._is_linux:
            return self._not_linux()
        iface = self._settings.can_interface
        try:
            result = await self._run(
                [IP, "-details", "-json", "link", "show", "dev", iface], timeout=self._settings.command_timeout_s,
            )
        except ExecutableNotFound as exc:
            return CheckOutcome.unknown(
                f"Cannot read the state of {iface}: the `ip` tool is not installed",
                error=str(exc), hint="sudo apt install -y iproute2",
            )
        if result.timed_out:
            return CheckOutcome.fail(f"`ip link show` timed out reading {iface}", error="timeout")
        try:
            link = json.loads(result.stdout)[0] if result.stdout.strip() else None
        except (json.JSONDecodeError, IndexError, KeyError):
            link = None
        if not isinstance(link, dict):
            return CheckOutcome.fail(
                f"Could not read the state of {iface}",
                error=_tail(result.stderr) or f"ip exited with {result.exit_code} and no usable output",
            )

        flags = link.get("flags") or []
        info = link.get("linkinfo") or {}
        data = info.get("info_data") or {}
        can_state = data.get("state")
        details = {
            "operstate": link.get("operstate"),
            "kind": info.get("info_kind"),
            "state": can_state,
            "fd": "FD" in (data.get("ctrlmode") or []),
            "bitrate": (data.get("bittiming") or {}).get("bitrate"),
            "data_bitrate": (data.get("data_bittiming") or {}).get("bitrate"),
            "restart_ms": data.get("restart_ms"),
        }
        configure_hint = f"Configure and bring the interface up: `openarm-can-cli -i {iface} can_configure`."

        if "UP" not in flags:
            return CheckOutcome.fail(f"{iface} is administratively down", hint=configure_hint, **details)
        if can_state in ("BUS-OFF", "STOPPED"):
            return CheckOutcome.fail(
                f"{iface} is in CAN state {can_state}",
                hint=(
                    "Power off, check wiring and termination resistors, then restore the interface: "
                    f"`openarm-can-cli -i {iface} can_configure`."
                ),
                **details,
            )
        if "LOWER_UP" not in flags:
            return CheckOutcome.fail(
                f"{iface} is up but has no carrier (bus-off or adapter unplugged)", hint=configure_hint, **details,
            )
        summary = f"{iface} is up"
        if can_state:
            summary += f" (CAN state {can_state}"
            if details["bitrate"]:
                summary += f", {details['bitrate']} bps"
                if details["fd"] and details["data_bitrate"]:
                    summary += f" / {details['data_bitrate']} bps FD"
            summary += ")"
        return CheckOutcome.ok(summary, **details)

    # -- motors ---------------------------------------------------------

    async def probe_motors(self) -> MotorProbe:
        """Read motor registers with `show_param` (no torque, no writes).

        A full `discover` baudrate scan is deliberately not run here: it
        reconfigures the CAN interface with sudo and is an operator action.
        """
        expected = list(self._settings.expected_motor_ids)

        def both(outcome: CheckOutcome) -> MotorProbe:
            return MotorProbe(discovery=outcome, communication=outcome)

        if not self._is_linux:
            return both(self._not_linux())
        if not self._settings.active_probes:
            return both(CheckOutcome.unknown(
                "Motor probing is disabled (MIRALITY_ACTIVE_PROBES=false); motor communication is not verified",
            ))

        observer_probe = self._probe_from_can_observer(await self._poll_can_observer())
        if observer_probe is not None:
            return observer_probe
        if not self._settings.physical_can_active_refresh:
            return both(CheckOutcome.unknown(
                "Passive CAN listening is enabled; without visible controller STATE traffic, motor communication cannot be verified",
                hint="This mode intentionally avoids adding query traffic while another controller owns the bus.",
            ))

        iface = self._settings.can_interface
        try:
            result = await self._run([CAN_CLI, "-i", iface, "show_param"], timeout=SHOW_PARAM_TIMEOUT_S)
        except ExecutableNotFound as exc:
            return both(CheckOutcome.unknown(
                "Cannot verify motors: openarm-can-cli is not installed",
                error=str(exc),
                hint="sudo add-apt-repository -y ppa:openarm/main && sudo apt install -y openarm-can-utils",
            ))
        if result.timed_out:
            return both(CheckOutcome.fail(
                f"openarm-can-cli show_param did not finish within {SHOW_PARAM_TIMEOUT_S:.0f} s", error="timeout",
            ))
        if result.exit_code != 0:
            return both(CheckOutcome.fail(
                "openarm-can-cli show_param failed",
                error=_tail(result.stderr) or f"exit code {result.exit_code}",
                hint=f"Check that {iface} is configured for CAN-FD: `openarm-can-cli -i {iface} can_configure`.",
            ))

        parsed = parse_show_param(result.stdout)
        if not any(motor_id in parsed for motor_id in expected):
            return both(CheckOutcome.fail(
                "openarm-can-cli show_param produced no recognisable motor report",
                error=_tail(result.stdout) or "empty output",
            ))

        motors = []
        for motor_id in expected:
            responded = bool(parsed.get(motor_id, {}).get("responded"))
            motors.append(MotorReading(
                id=motor_id, detected=responded, responding=responded,
                fault=None if responded else "No response to register query",
            ))
        responding = [m.id for m in motors if m.responding]
        missing = [m.id for m in motors if not m.responding]
        modes = {motor_id: parsed[motor_id]["control_mode"] for motor_id in responding}
        no_response_hint = (
            "Check motor power, CAN wiring (J4-J8 harness wears first), termination resistors and motor IDs. "
            f"A baudrate mismatch can be found with `openarm-can-cli -i {iface} discover` (operator action)."
        )

        if missing:
            discovery = CheckOutcome.fail(
                f"{len(responding)}/{len(expected)} expected motors found; no answer from IDs {missing}",
                hint=no_response_hint, detected_ids=responding, missing_ids=missing,
            )
            communication = CheckOutcome.fail(
                f"{len(responding)}/{len(expected)} motors answered a register query",
                hint=no_response_hint, responding_ids=responding, silent_ids=missing,
            )
        else:
            discovery = CheckOutcome.ok(
                f"All {len(expected)} expected motors found (IDs {expected[0]}-{expected[-1]})", detected_ids=responding,
            )
            communication = CheckOutcome.ok(
                f"All {len(expected)} motors answered a register query", responding_ids=responding, control_modes=modes,
            )
        self._last_motors = motors
        self._last_motor_probe_at = datetime.now(timezone.utc)
        return MotorProbe(discovery=discovery, communication=communication, motors=motors)

    # -- leader (KER) ---------------------------------------------------

    async def check_leader_device(self) -> CheckOutcome:
        if not self._is_linux:
            return self._not_linux()
        hint = (
            "Connect the KER by USB-C, attach it to WSL with usbipd, and install the udev rule "
            '`SUBSYSTEM=="usb", ATTRS{idVendor}=="303a", MODE="0666"`.'
        )
        devices = self._usb_devices()
        if devices is None:
            return CheckOutcome.fail(
                "No USB bus is visible to Linux, so the KER cannot be attached",
                error="/sys/bus/usb/devices does not exist", hint=hint,
            )
        m5 = [device for device in devices if device.vendor == KER_USB_VENDOR]
        for device in m5:
            if device.product == KER_USB_PRODUCT:
                return CheckOutcome.ok(
                    f"KER USB device {device.usb_id} is attached", usb_id=device.usb_id, product=device.name,
                )
        if m5:
            return CheckOutcome.fail(
                f"An M5Stack device ({m5[0].usb_id}) is attached but it is not in KER USB vendor mode "
                f"(expected {KER_USB_VENDOR}:{KER_USB_PRODUCT})",
                hint="Press RST once on the M5Stack to leave flashing mode.",
            )
        return CheckOutcome.fail(f"KER USB device {KER_USB_VENDOR}:{KER_USB_PRODUCT} is not attached", hint=hint)

    async def probe_leader_streaming(self) -> CheckOutcome:
        if not self._is_linux:
            return self._not_linux()
        if self._ker_stream_observer is not None:
            managed = self._ker_stream_observer()
            if managed is not None:
                return managed
        if not self._settings.active_probes:
            return CheckOutcome.unknown(
                "KER stream probing is disabled (MIRALITY_ACTIVE_PROBES=false); streaming is not verified",
            )
        try:
            result = await self._run([KER_CLI, "stream"], timeout=KER_STREAM_WINDOW_S, interrupt_on_timeout=True)
        except ExecutableNotFound as exc:
            return CheckOutcome.unknown(
                "Cannot verify KER streaming: openarm-ker-cli is not installed",
                error=str(exc), hint="uv pip install openarm_ker",
            )

        frames = [f for line in result.stdout.splitlines() if (f := parse_stream_line(line))]
        if frames and frames[-1].received > 0:
            last = frames[-1]
            return CheckOutcome.ok(
                f"KER is streaming encoder data ({last.rate_hz} Hz, {len(last.channels)} channels)",
                rate_hz=last.rate_hz, received=last.received, lost=last.lost,
                checksum_errors=last.checksum_errors, channels=len(last.channels),
            )
        if not result.timed_out and result.exit_code not in (0, None):
            return CheckOutcome.fail(
                "openarm-ker-cli could not open the KER stream",
                error=_tail(result.stderr) or f"exit code {result.exit_code}",
                hint="Another program may be using the KER, or the udev rule for vendor 303a is missing.",
            )
        return CheckOutcome.fail(
            f"No encoder frames received from the KER within {KER_STREAM_WINDOW_S:.0f} s",
            error=_tail(result.stderr) or None,
            hint="Press the green button on the KER display to start streaming and check the encoder daisy chain.",
        )

    # -- cameras --------------------------------------------------------

    async def check_camera(self, side: CameraSide) -> CheckOutcome:
        if not self._is_linux:
            return self._not_linux()
        configured = (
            self._settings.camera_right_device if side == "right" else self._settings.camera_left_device
        )
        variable = f"CAMERA_{side.upper()}_DEVICE"
        path = self._dev / configured.removeprefix("/dev/")
        if not path.exists():
            video_nodes = len(list(self._dev.glob("video*")))
            return CheckOutcome.fail(
                f"{side.capitalize()} camera device {configured} not found ({video_nodes} video device(s) present)",
                hint=(
                    "Attach the Arducam to WSL with usbipd and create the udev symlink from the OpenArm camera "
                    f"setup, or point {variable} at the right /dev/video* node."
                ),
                video_devices=video_nodes,
            )
        if self._require_char_device and not stat.S_ISCHR(path.stat().st_mode):
            return CheckOutcome.fail(f"{configured} exists but is not a video device node")
        return CheckOutcome.ok(
            f"{side.capitalize()} camera device node {configured} is present (frame capture not verified)",
            device=configured,
        )

    # -- readiness ------------------------------------------------------

    async def readiness(self) -> Readiness:
        # Torque/armed state is readable from the motor status nibble once a
        # state frame has arrived. It remains unknown before any measurement;
        # calibration still has no verified read-only source.
        now = datetime.now(timezone.utc)
        enabled_values = []
        for motor_id in self._settings.expected_motor_ids:
            axis = self._can_observer.snapshot().axes.get(motor_id)
            if axis and self._axis_fresh(
                axis.last_feedback_at, now, self._settings.physical_can_stale_after_s
            ):
                enabled_values.append(axis.enabled)
        if not enabled_values or any(value is None for value in enabled_values):
            enabled = None
        else:
            enabled = any(enabled_values)
        return Readiness(calibrated=None, enabled=enabled)

    # -- telemetry --------------------------------------------------------

    async def read_telemetry(self) -> TelemetrySnapshot:
        """Read actual physical state through the single read-only CAN observer.

        Values are copied only from decoded STATE response frames. Before the
        first response every measurement is None; after a dropout the last
        measured values remain attached to their original ``last_feedback_at``
        timestamp and freshness is represented separately.
        """
        observation = await self._poll_can_observer()
        now = datetime.now(timezone.utc)
        motors: dict[int, MotorReading] = {}
        feedback: dict[int, datetime] = {}
        fresh_count = 0
        measured_count = 0

        for motor_id in self._settings.expected_motor_ids:
            axis = observation.axes.get(motor_id)
            if axis is None or axis.frames == 0:
                motors[motor_id] = MotorReading(id=motor_id, detected=False, responding=False)
                continue
            assert axis.last_feedback_at is not None
            fresh = self._axis_fresh(
                axis.last_feedback_at, now, self._settings.physical_can_stale_after_s
            )
            measured_count += 1
            fresh_count += int(fresh)
            feedback[motor_id] = axis.last_feedback_at
            motors[motor_id] = MotorReading(
                id=motor_id,
                detected=True,
                responding=fresh,
                enabled=axis.enabled,
                position_rad=axis.position_rad,
                velocity_rad_s=axis.velocity_rad_s,
                acceleration_rad_s2=None,  # not present in the Damiao STATE frame
                torque_nm=axis.torque_nm,
                control=None,  # no controller owns commands in this milestone
                temperature_mos_c=axis.temperature_mos_c,
                temperature_rotor_c=axis.temperature_rotor_c,
                fault=axis.fault,
            )

        if measured_count == 0:
            if observation.error:
                measurement_state = MeasurementState.ERROR
            elif observation.state == "disabled":
                measurement_state = MeasurementState.UNAVAILABLE
            else:
                measurement_state = MeasurementState.CONNECTING
        elif fresh_count == 0:
            measurement_state = MeasurementState.STALE
        else:
            measurement_state = MeasurementState.AVAILABLE

        return TelemetrySnapshot(
            source=TelemetrySource.PHYSICAL,
            captured_at=now,
            motors=motors,
            motor_feedback_at=feedback,
            measurement_state=measurement_state,
            measurement_error=observation.error,
            stale_after_s=self._settings.physical_can_stale_after_s,
        )

    async def aclose(self) -> None:
        await asyncio.to_thread(self._can_observer.close)
