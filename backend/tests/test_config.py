import pytest

from app.core.config import ConfigError, load_settings
from app.hardware.mock_provider import MockHardwareProvider
from app.hardware.openarm_provider import OpenArmHardwareProvider
from app.schemas.common import Mode
from app.services.hardware_manager import HardwareManager, build_provider
from app.services.process_manager import ProcessManager


def test_defaults_to_simulation():
    settings = load_settings({})
    assert settings.mode is Mode.SIMULATION
    assert settings.simulated
    assert settings.robot == "pedestal"
    assert settings.leader == "ker"
    assert settings.can_interface == "can0"
    assert settings.check_interval_s == 3
    assert settings.expected_motor_ids == (1, 2, 3, 4, 5, 6, 7, 8)
    assert settings.host == "127.0.0.1"


def test_environment_overrides():
    settings = load_settings({
        "MIRALITY_MODE": "hardware",
        "CAN_INTERFACE": "can1",
        "HARDWARE_CHECK_INTERVAL": "1.5",
        "MIRALITY_ACTIVE_PROBES": "false",
        "CAN_ADAPTER_USB_ID": "1D50:606F",
    })
    assert settings.mode is Mode.HARDWARE
    assert not settings.simulated
    assert settings.can_interface == "can1"
    assert settings.check_interval_s == 1.5
    assert settings.active_probes is False
    assert settings.can_adapter_usb_id == "1d50:606f"


@pytest.mark.parametrize("env", [
    {"MIRALITY_MODE": "simulaton"},
    {"ROBOT": "cell"},
    {"LEADER": "vr"},
    {"CAN_INTERFACE": "can0; rm -rf /"},
    {"HARDWARE_CHECK_INTERVAL": "0"},
    {"HARDWARE_CHECK_INTERVAL": "fast"},
    {"MIRALITY_ACTIVE_PROBES": "maybe"},
    {"CAMERA_RIGHT_DEVICE": "/etc/passwd"},
])
def test_invalid_configuration_is_rejected(env):
    with pytest.raises(ConfigError):
        load_settings(env)


def test_mode_selects_provider_without_fallback(sim_settings, hw_settings):
    processes = ProcessManager(())
    assert isinstance(build_provider(sim_settings, processes), MockHardwareProvider)
    real = build_provider(hw_settings, processes)
    assert isinstance(real, OpenArmHardwareProvider)
    assert real.simulated is False


def test_manager_refuses_a_simulated_provider_in_hardware_mode(hw_settings, sim_settings):
    with pytest.raises(RuntimeError):
        HardwareManager(hw_settings, provider=MockHardwareProvider(sim_settings))
