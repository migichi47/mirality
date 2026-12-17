"""Environment-based configuration.

Every value is validated at startup. An invalid value stops the service
instead of being replaced by a default, so a typo in MIRALITY_MODE can never
turn a real-hardware deployment into a simulated one.
"""

import json
import os
import re
from collections.abc import Mapping
from pathlib import Path
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, ValidationError, field_validator

from app.schemas.common import Mode

EXPECTED_MOTOR_IDS: tuple[int, ...] = (1, 2, 3, 4, 5, 6, 7, 8)
ROBOT_NAME = "OpenArm 2.0"

_MODE_ALIASES = {
    "simulation": Mode.SIMULATION,
    "sim": Mode.SIMULATION,
    "hardware": Mode.HARDWARE,
    "real": Mode.HARDWARE,
    "mujoco": Mode.MUJOCO,
    "mj": Mode.MUJOCO,
}
_TRUE = {"1", "true", "yes", "on"}
_FALSE = {"0", "false", "no", "off"}


class ConfigError(ValueError):
    pass


class Settings(BaseModel):
    model_config = ConfigDict(frozen=True)

    mode: Mode = Mode.SIMULATION
    robot: str = "pedestal"
    leader: str = "ker"
    can_interface: str = "can0"
    check_interval_s: float = Field(default=3.0, ge=0.2, le=3600)
    probe_interval_s: float = Field(default=60.0, ge=1, le=86400)
    active_probes: bool = True
    command_timeout_s: float = Field(default=5.0, ge=0.5, le=120)
    host: str = "127.0.0.1"
    port: int = Field(default=8765, ge=1, le=65535)
    cors_origins: tuple[str, ...] = ("http://localhost:3000", "http://127.0.0.1:3000")
    log_level: str = "INFO"
    log_format: str = "json"
    sim_scenario: str = "healthy"
    camera_right_device: str = "/dev/camera_wrist_right"
    camera_left_device: str = "/dev/camera_wrist_left"
    camera_head_stereo_device: str | None = None
    camera_ceiling_device: str | None = None
    camera_capture_width: int = Field(default=960, ge=160, le=3840)
    camera_capture_height: int = Field(default=600, ge=120, le=2160)
    camera_capture_fps: float = Field(default=30.0, ge=1.0, le=120.0)
    recording_root: str = "data/recordings"
    recording_root_source: Literal["default", "saved", "environment"] = "default"
    recording_config_path: str | None = None
    recording_fps: float = Field(default=10.0, ge=1.0, le=60.0)
    recording_min_free_bytes: int = Field(default=500 * 1024 * 1024, ge=0)
    can_adapter_usb_id: str | None = None
    expected_motor_ids: tuple[int, ...] = EXPECTED_MOTOR_IDS
    telemetry_hz: float = Field(default=10.0, ge=1.0, le=60.0)
    sim_max_joint_speed: float = Field(default=1.0, gt=0, le=10.0)
    physical_can_active_refresh: bool = True
    physical_can_stale_after_s: float = Field(default=1.0, gt=0.1, le=60.0)

    @field_validator("robot")
    @classmethod
    def _robot(cls, value: str) -> str:
        if value != "pedestal":
            raise ValueError("only ROBOT=pedestal is supported by this deployment")
        return value

    @field_validator("leader")
    @classmethod
    def _leader(cls, value: str) -> str:
        if value != "ker":
            raise ValueError("only LEADER=ker is supported by this deployment")
        return value

    @field_validator("can_interface")
    @classmethod
    def _can_interface(cls, value: str) -> str:
        if not re.fullmatch(r"(can|vcan|slcan)\d{1,2}", value):
            raise ValueError("CAN_INTERFACE must look like can0, vcan0 or slcan0")
        return value

    @field_validator("can_adapter_usb_id")
    @classmethod
    def _usb_id(cls, value: str | None) -> str | None:
        if value is None:
            return None
        if not re.fullmatch(r"[0-9a-fA-F]{4}:[0-9a-fA-F]{4}", value):
            raise ValueError("CAN_ADAPTER_USB_ID must be vendor:product hex, e.g. 1d50:606f")
        return value.lower()

    @field_validator(
        "camera_right_device",
        "camera_left_device",
        "camera_head_stereo_device",
        "camera_ceiling_device",
    )
    @classmethod
    def _device_path(cls, value: str | None) -> str | None:
        if value is None:
            return None
        if not value.startswith("/dev/") or ".." in value:
            raise ValueError("camera devices must be paths under /dev/")
        return value

    @field_validator("log_level")
    @classmethod
    def _log_level(cls, value: str) -> str:
        value = value.upper()
        if value not in {"DEBUG", "INFO", "WARNING", "ERROR"}:
            raise ValueError("MIRALITY_LOG_LEVEL must be DEBUG, INFO, WARNING or ERROR")
        return value

    @field_validator("log_format")
    @classmethod
    def _log_format(cls, value: str) -> str:
        if value not in {"json", "text"}:
            raise ValueError("MIRALITY_LOG_FORMAT must be json or text")
        return value

    @field_validator("sim_scenario")
    @classmethod
    def _scenario(cls, value: str) -> str:
        if value not in {"healthy", "partial", "disconnected"}:
            raise ValueError("MIRALITY_SIM_SCENARIO must be healthy, partial or disconnected")
        return value

    @property
    def simulated(self) -> bool:
        return self.mode is not Mode.HARDWARE


def _parse_bool(name: str, raw: str) -> bool:
    value = raw.strip().lower()
    if value in _TRUE:
        return True
    if value in _FALSE:
        return False
    raise ConfigError(f"{name} must be a boolean (true/false), got {raw!r}")


def recording_config_path(env: Mapping[str, str]) -> Path:
    """Return the local file used for persisted recording preferences."""
    if configured := env.get("MIRALITY_CONFIG_DIR"):
        return Path(configured).expanduser() / "recording.json"
    base = Path(env.get("XDG_CONFIG_HOME", str(Path.home() / ".config"))).expanduser()
    return base / "mirality" / "recording.json"


def _saved_recording_root(path: Path) -> str | None:
    try:
        value = json.loads(path.read_text(encoding="utf-8")).get("recording_root")
    except (OSError, ValueError, TypeError):
        return None
    if not isinstance(value, str) or not value.strip():
        return None
    candidate = Path(value.strip()).expanduser()
    return str(candidate.resolve()) if candidate.is_absolute() else None


def load_settings(env: Mapping[str, str] | None = None) -> Settings:
    env = os.environ if env is None else env
    values: dict[str, object] = {}
    config_path = recording_config_path(env)
    values["recording_config_path"] = str(config_path)

    def take(name: str, field: str) -> None:
        raw = env.get(name)
        if raw is not None and raw.strip() != "":
            values[field] = raw.strip()

    if (raw_mode := env.get("MIRALITY_MODE")) is not None and raw_mode.strip():
        mode = _MODE_ALIASES.get(raw_mode.strip().lower())
        if mode is None:
            raise ConfigError(
                f"MIRALITY_MODE must be 'simulation', 'hardware' or 'mujoco', got {raw_mode!r}. "
                "Refusing to start rather than guess an operating mode."
            )
        values["mode"] = mode

    take("ROBOT", "robot")
    take("LEADER", "leader")
    take("CAN_INTERFACE", "can_interface")
    take("HARDWARE_CHECK_INTERVAL", "check_interval_s")
    take("HARDWARE_PROBE_INTERVAL", "probe_interval_s")
    take("MIRALITY_COMMAND_TIMEOUT", "command_timeout_s")
    take("MIRALITY_HOST", "host")
    take("MIRALITY_PORT", "port")
    take("MIRALITY_LOG_LEVEL", "log_level")
    take("MIRALITY_LOG_FORMAT", "log_format")
    take("MIRALITY_SIM_SCENARIO", "sim_scenario")
    take("CAMERA_RIGHT_DEVICE", "camera_right_device")
    take("CAMERA_LEFT_DEVICE", "camera_left_device")
    take("CAMERA_HEAD_STEREO_DEVICE", "camera_head_stereo_device")
    take("CAMERA_CEILING_DEVICE", "camera_ceiling_device")
    take("MIRALITY_CAMERA_WIDTH", "camera_capture_width")
    take("MIRALITY_CAMERA_HEIGHT", "camera_capture_height")
    take("MIRALITY_CAMERA_FPS", "camera_capture_fps")
    if (raw_root := env.get("MIRALITY_RECORDING_ROOT")) is not None and raw_root.strip():
        values["recording_root"] = raw_root.strip()
        values["recording_root_source"] = "environment"
    elif saved_root := _saved_recording_root(config_path):
        values["recording_root"] = saved_root
        values["recording_root_source"] = "saved"
    take("MIRALITY_RECORDING_FPS", "recording_fps")
    take("MIRALITY_RECORDING_MIN_FREE_BYTES", "recording_min_free_bytes")
    take("CAN_ADAPTER_USB_ID", "can_adapter_usb_id")
    take("MIRALITY_TELEMETRY_HZ", "telemetry_hz")
    take("MIRALITY_SIM_MAX_JOINT_SPEED", "sim_max_joint_speed")
    take("MIRALITY_PHYSICAL_CAN_STALE_AFTER", "physical_can_stale_after_s")

    if (raw := env.get("MIRALITY_ACTIVE_PROBES")) is not None and raw.strip():
        values["active_probes"] = _parse_bool("MIRALITY_ACTIVE_PROBES", raw)
    if (raw := env.get("MIRALITY_PHYSICAL_CAN_REFRESH")) is not None and raw.strip():
        values["physical_can_active_refresh"] = _parse_bool("MIRALITY_PHYSICAL_CAN_REFRESH", raw)
    if (raw := env.get("MIRALITY_CORS_ORIGINS")) is not None and raw.strip():
        values["cors_origins"] = tuple(o.strip().rstrip("/") for o in raw.split(",") if o.strip())

    try:
        return Settings(**values)
    except ValidationError as exc:
        problems = "; ".join(
            f"{'.'.join(str(p) for p in err['loc'])}: {err['msg']}" for err in exc.errors()
        )
        raise ConfigError(problems) from exc
