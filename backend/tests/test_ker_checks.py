"""KER USB detection and dependency checks against a fake filesystem/runner."""

import pytest

from app.ker.checks import (
    KER_CLI,
    KERDependencyChecker,
    KERDeviceDetector,
)
from app.schemas.common import CheckStatus
from tests.conftest import FakeRunner, make_usb_device, result

pytestmark = pytest.mark.anyio

LSUSB_OUT = (
    "Bus 002 Device 001: ID 1d6b:0003 Linux Foundation 3.0 root hub\n"
    "Bus 001 Device 007: ID 303a:4002 M5Stack CoreS3\n"
)


def make_ker(sysfs, dev_root, *, busnum="1", devnum="7", product="4002", label="M5Stack CoreS3"):
    entry = make_usb_device(sysfs, "1-2", "303a", product, label)
    (entry / "busnum").write_text(busnum + "\n")
    (entry / "devnum").write_text(devnum + "\n")
    node = dev_root / "bus" / "usb" / busnum.zfill(3) / devnum.zfill(3)
    node.parent.mkdir(parents=True, exist_ok=True)
    node.touch()
    return entry, node


def make_detector(tmp_path, runner=None):
    sysfs = tmp_path / "sys"
    dev = tmp_path / "dev"
    dev.mkdir(exist_ok=True)
    return KERDeviceDetector(
        runner or FakeRunner(), sysfs_root=sysfs, dev_root=dev, platform="linux"
    )


async def test_device_detected(tmp_path):
    sysfs, dev = tmp_path / "sys", tmp_path / "dev"
    make_ker(sysfs, dev)
    make_usb_device(sysfs, "usb1", "1d6b", "0002", "root hub")
    runner = FakeRunner({"lsusb": result(LSUSB_OUT)})
    detection = await make_detector(tmp_path, runner).detect()

    assert detection.platform_linux is True
    assert detection.usb_bus_visible is True
    assert detection.lsusb_saw_device is True
    assert detection.device is not None
    assert detection.device.usb_id == "303a:4002"
    assert detection.device.dev_node is not None
    assert detection.device.accessible is True
    assert ("lsusb",) in runner.calls


async def test_device_not_detected(tmp_path):
    sysfs = tmp_path / "sys"
    make_usb_device(sysfs, "usb1", "1d6b", "0002", "root hub")
    detection = await make_detector(tmp_path, FakeRunner({"lsusb": result("Bus 001 Device 001: ID 1d6b:0002\n")})).detect()
    assert detection.device is None
    assert detection.lsusb_saw_device is False
    assert detection.usb_bus_visible is True


async def test_no_usb_bus(tmp_path):
    detection = await make_detector(tmp_path, FakeRunner({"lsusb": result("")})).detect()
    assert detection.usb_bus_visible is False
    assert detection.device is None


async def test_lsusb_missing(tmp_path):
    sysfs = tmp_path / "sys"
    make_ker(sysfs, tmp_path / "dev")
    detection = await make_detector(tmp_path, FakeRunner()).detect()  # no lsusb executable
    assert detection.lsusb_available is False
    assert detection.lsusb_saw_device is None
    assert detection.device is not None  # sysfs detection still works


async def test_lsusb_failure_is_reported_not_fatal(tmp_path):
    sysfs = tmp_path / "sys"
    make_ker(sysfs, tmp_path / "dev")
    runner = FakeRunner({"lsusb": result(stderr="cannot open /dev/bus/usb", exit_code=1)})
    detection = await make_detector(tmp_path, runner).detect()
    assert detection.device is not None
    assert detection.lsusb_saw_device is None
    assert "cannot open" in detection.error


async def test_permission_denied(tmp_path):
    sysfs, dev = tmp_path / "sys", tmp_path / "dev"
    _, node = make_ker(sysfs, dev)
    node.chmod(0o000)
    detection = await make_detector(tmp_path).detect()
    assert detection.device is not None
    assert detection.device.accessible is False


async def test_m5stack_in_flash_mode_is_not_the_ker(tmp_path):
    sysfs = tmp_path / "sys"
    make_usb_device(sysfs, "1-9", "303a", "1001", "USB JTAG/serial debug unit")
    detection = await make_detector(tmp_path).detect()
    assert detection.device is None
    assert detection.other_m5stack_id == "303a:1001"


async def test_non_linux_platform(tmp_path):
    detector = KERDeviceDetector(
        FakeRunner(), sysfs_root=tmp_path / "sys", dev_root=tmp_path / "dev", platform="win32"
    )
    detection = await detector.detect()
    assert detection.platform_linux is False
    assert detection.device is None


# -- dependency checks -----------------------------------------------------


def make_checker(tmp_path, runner=None, *, detector=None, libusb_lib=True):
    detector = detector or make_detector(tmp_path, runner)
    return KERDependencyChecker(
        runner or FakeRunner(), detector,
        udev_dirs=[tmp_path / "udev"], include_roots=[tmp_path / "include"],
        libusb_library_present=lambda: libusb_lib, platform="linux",
    )


async def test_dependencies_all_present(tmp_path):
    (tmp_path / "sys").mkdir(exist_ok=True)
    (tmp_path / "sys" / "bus" / "usb" / "devices").mkdir(parents=True)
    (tmp_path / "udev").mkdir()
    (tmp_path / "udev" / "99-m5stack.rules").write_text(
        'SUBSYSTEM=="usb", ATTRS{idVendor}=="303a", MODE="0666"\n'
    )
    (tmp_path / "include" / "libusb-1.0").mkdir(parents=True)
    (tmp_path / "include" / "libusb-1.0" / "libusb.h").touch()
    make_ker(tmp_path / "sys", tmp_path / "dev")

    runner = FakeRunner({"lsusb": result(LSUSB_OUT), "openarm-ker-cli": result()})
    checks = await make_checker(tmp_path, runner).check_all()
    outcomes = {check_id: outcome for check_id, _, outcome, _ in checks}

    assert outcomes["platform"].status is CheckStatus.PASS
    assert outcomes["lsusb"].status is CheckStatus.PASS
    assert outcomes["usb_enumeration"].status is CheckStatus.PASS
    assert outcomes["libusb"].status is CheckStatus.PASS
    assert outcomes["ker_cli"].status is CheckStatus.PASS
    assert outcomes["python_env"].status is CheckStatus.PASS
    assert outcomes["udev_rule"].status is CheckStatus.PASS
    assert outcomes["device_permissions"].status is CheckStatus.PASS


async def test_missing_ker_cli(tmp_path):
    checker = make_checker(tmp_path, FakeRunner({"lsusb": result("")}))
    outcome = checker.check_ker_cli()
    assert outcome.status is CheckStatus.FAIL
    assert "openarm_ker" in outcome.hint


async def test_missing_udev_rule(tmp_path):
    (tmp_path / "udev").mkdir()
    checker = make_checker(tmp_path, FakeRunner())
    outcome = checker.check_udev_rule()
    assert outcome.status is CheckStatus.FAIL
    assert "udevadm" in outcome.hint


async def test_udev_rule_without_mode_is_unknown(tmp_path):
    (tmp_path / "udev").mkdir()
    (tmp_path / "udev" / "99-m5stack.rules").write_text(
        'SUBSYSTEM=="usb", ATTRS{idVendor}=="303a", OWNER="openarm"\n'
    )
    checker = make_checker(tmp_path, FakeRunner())
    assert checker.check_udev_rule().status is CheckStatus.UNKNOWN


async def test_missing_libusb(tmp_path):
    (tmp_path / "include").mkdir()  # no headers anywhere
    checker = make_checker(tmp_path, FakeRunner(), libusb_lib=False)
    outcome = checker.check_libusb()
    assert outcome.status is CheckStatus.FAIL
    assert "libusb-1.0-0-dev" in outcome.hint


async def test_unsupported_platform(tmp_path):
    runner = FakeRunner()
    detector = KERDeviceDetector(runner, platform="win32")
    checker = KERDependencyChecker(runner, detector, platform="win32")
    checks = await checker.check_all()
    outcomes = {check_id: outcome for check_id, _, outcome, _ in checks}
    assert outcomes["platform"].status is CheckStatus.FAIL
    assert outcomes["ker_cli"].status is CheckStatus.UNKNOWN
    assert "device_permissions" not in outcomes
