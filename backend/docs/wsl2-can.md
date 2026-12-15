# WSL2 + SocketCAN + USB passthrough: investigation

Target: Windows + WSL2 Ubuntu 22.04, OpenArm 2.0 over CAN-FD through a
USB-to-CAN adapter, KER over USB-C, two UVC cameras.

**Conclusion so far: plausible, not proven.** The Linux side of this PC has
every kernel module needed. The USB side has not been tested at all, because
`usbipd-win` is not installed and no adapter was attached. Nothing below was run
against hardware.

## What was checked on this PC (2026-12-15)

| Item | Result |
|---|---|
| WSL | 3.0.5.0, Ubuntu-22.04, WSL version 2, `systemd=true` |
| Kernel | `6.18.58.1-microsoft-standard-WSL2` (stock Microsoft kernel) |
| Loadable module support | `CONFIG_MODULES=y` |
| CAN core | `can`, `can-raw`, `can-dev` present as modules; `CONFIG_CAN_NETLINK=y` |
| Virtual / serial CAN | `vcan`, `slcan` present |
| USB CAN drivers | `gs_usb`, `peak_usb`, `kvaser_usb`, `8dev_usb`, `ems_usb`, `esd_usb`, `etas_es58x`, `f81604`, `mcba_usb`, `ucan` present |
| USB/IP client | `vhci-hcd` present (`CONFIG_USBIP_VHCI_HCD=m`) |
| KER serial / cameras | `cdc-acm` and `uvcvideo` present |
| Modules currently loaded | none of the above |
| CAN interfaces | none (`ip link` shows only `lo`, `eth0`) |
| USB bus in WSL | `/sys/bus/usb/devices` does not exist (nothing attached) |
| `usbipd-win` on Windows | **not installed** |
| `can-utils` in WSL | not installed (apt candidate 2020.11.0-1) |
| `sudo` in WSL | asks for a password |
| Windows → WSL `localhost` forwarding | works (backend on `127.0.0.1:8765` in WSL reached from Windows) |

A stock kernel with the CAN modules already built is the favourable case; older
WSL2 kernels (5.15 series) shipped without them and needed a custom kernel.

Not checked: loading the modules (needs sudo), attaching any device, bringing
up an interface, CAN-FD bit timing, real traffic.

## Required setup

### 1. USB passthrough (Windows, administrator PowerShell)

```powershell
winget install --interactive --exact dorssel.usbipd-win
usbipd list                              # find the adapter's BUSID
usbipd bind --busid <BUSID>              # once per device, needs admin
usbipd attach --wsl --busid <BUSID>      # after every replug / reboot
```

The same three steps are needed for the KER (USB ID `303a:4002`) and each
camera. `usbipd attach --wsl --auto-attach --busid <BUSID>` keeps re-attaching
a device, at the cost of one open terminal per device. While attached to WSL a
device is not usable from Windows.

### 2. Linux modules (inside WSL)

```bash
sudo modprobe can can_raw can_dev
sudo modprobe gs_usb        # or the driver for the actual adapter
```

To load them at every WSL start (systemd is enabled here), list them in
`/etc/modules-load.d/can.conf`, one per line.

Which driver is needed depends on the adapter. `gs_usb` covers candleLight-
firmware adapters; CAN-FD additionally needs an adapter and firmware that
support FD. OpenArm recommends the CAN-FD devices from the OpenArm 1.0 BOM; the
adapter Mirality will use has not been identified.

### 3. SocketCAN interface requirements

- A network interface of type CAN (`can0`) created by the adapter's driver.
- Configured for CAN-FD, 1 Mbit/s nominal and 5 Mbit/s data, then brought up:

```bash
sudo apt install -y can-utils iproute2
openarm-can-cli -i can0 can_configure
# equivalent: sudo ip link set can0 type can bitrate 1000000 dbitrate 5000000 fd on && sudo ip link set can0 up
```

`can_configure` calls `sudo ip link set`, so it needs root.

### 4. Verification, in order

```bash
lsusb                              # adapter, KER (303a:4002), cameras visible?
ip -details link show can0         # exists? UP? state ERROR-ACTIVE? fd on?
candump can0                       # raw frames (needs can-utils)
openarm-can-cli -i can0 show_param # motors answer? read-only
openarm-ker-cli ping               # KER answers?
ls -l /dev/video* /dev/camera_wrist_*
```

Then start Mirality Core with `MIRALITY_MODE=hardware`; the dashboard's
Hardware Diagnostics panel reports the same chain with the failing step and a
hint. `show_param` is the first step that needs the arm powered.

Do **not** use `openarm-can-cli monitor` or `diagnose` as a connectivity test
unless the workspace is clear: both enable motor torque while they run.

## Known limitations and open risks

- **Adapter support is unverified.** Driver availability does not prove the
  specific adapter works over USB/IP, especially at CAN-FD data rates.
- **Timing.** USB/IP adds latency and jitter to every frame. OpenArm control
  loops run at 250 Hz and above; whether teleoperation is stable through this
  path is unknown and must be measured (`openarm-can-cli diagnose` reports
  per-axis loss, but it enables torque).
- **Re-attach.** Devices detach on unplug, Windows sleep and WSL restart.
- **Three or four devices at once** (adapter, KER, two cameras) through USB/IP
  is untested; UVC video at 1920x1200 is the heaviest load.
- **Interface state is not persistent.** After each WSL start the modules must
  be loaded and `can0` configured again.
- **Privileges.** Interface setup needs sudo; device access needs the udev
  rules from the OpenArm docs (KER: vendor `303a`; cameras: symlinks).
- **Ubuntu version.** The OpenArm data-collection docs target Ubuntu 24.04 /
  Python 3.12. Whether the OpenArm PPA packages install on 22.04 is unchecked.

## Alternatives if WSL2 cannot support the adapter

1. **Native Ubuntu** on the operator PC (dual boot) or a small dedicated Linux
   PC next to the robot, running Mirality Core. The dashboard only needs
   `NEXT_PUBLIC_MIRALITY_API_URL`; exposing the backend beyond localhost would
   then require authentication, which v0.1 does not have.
2. **A custom WSL2 kernel** if a needed driver is missing from the stock one.
3. **A different adapter** with a driver that is present (see table above).
4. **A Windows-native CAN stack** is not an option with the current OpenArm
   software, which is built on Linux SocketCAN.
