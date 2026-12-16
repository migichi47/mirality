# KER device management

Mirality manages the **OpenArm KER** leader device (USB `303a:4002`) from inside
WSL2 Ubuntu 22.04: it detects the device, checks software prerequisites, runs
the documented `openarm-ker-cli ping`, and supervises a single managed
`openarm-ker-cli stream` process whose encoder frames are forwarded to the
dashboard over `/ws/ker`.

This is device management only. **Nothing here enables torque, moves the robot,
or starts teleoperation.** The only KER commands ever launched are `ping` and
`stream`.

```
Next.js dashboard ──HTTP/WS──► /api/ker/* + /ws/ker
                                 └─ KERService          one shared state, condition-published
                                      ├─ KERDeviceDetector     sysfs + lsusb + permissions
                                      ├─ KERDependencyChecker  libusb / CLI / udev / platform
                                      └─ ProcessManager        approved executables only
                                             └─► openarm-ker-cli stream ─► USB 303a:4002
```

KER state is independent of the follower robot and of the simulation mode:
`/api/ker/*` inspects the real machine in `simulation`, `mujoco` and `hardware`
mode alike, and never fabricates physical readings.

## 1. Detection (`POST /api/ker/detect`)

`KERDeviceDetector` checks, in order:

1. **Platform** — non-Linux platforms are reported, not probed (the backend is
   expected to run inside WSL2).
2. **USB enumeration** — whether `/sys/bus/usb/devices` exists. On this PC's
   WSL2 it does not exist until at least one device is attached through
   `usbipd-win`.
3. **sysfs scan** — every `idVendor`/`idProduct` pair for `303a`/`4002`. A
   `303a` device in a different product mode (e.g. flashing) is reported
   separately as `other_m5stack_id`, not as the KER.
4. **`lsusb`** — cross-checks the sysfs result (`usbutils` package). Missing
   `lsusb` is a failed check with a remediation hint, not a silent skip.
5. **Device node + permissions** — resolves `/dev/bus/usb/<bus>/<dev>` from
   sysfs `busnum`/`devnum` and probes read/write access with the process's own
   credentials.

The outcome lands in `KerStatus.usb`. A device visible in *Windows* is never
treated as visible inside WSL — the backend cannot inspect Windows at all and
reports `windows_usb_state: "unknown"`.

## 2. USB passthrough (usbipd-win)

WSL2 has no USB host controller of its own; devices are forwarded from Windows
with `usbipd-win`. When the KER is not visible, `usb.hint` explains:

```powershell
# on Windows, once:
winget install usbipd
usbipd list                                   # find the M5Stack/KER bus ID
usbipd bind --busid <busid>                   # administrator, once per device
usbipd attach --wsl -d Ubuntu-22.04 --busid <busid>
```

Mirality **never** runs `usbipd bind`/`attach` itself — attaching a device to
WSL is an explicit operator action. After attaching, `lsusb` inside WSL should
list `303a:4002`.

## 3. Dependencies and udev rule (`GET /api/ker/diagnostics`)

`KERDependencyChecker` reports one `CheckReport` per check; all run
unprivileged:

| Check | What is verified | Remediation hint |
|---|---|---|
| `platform` | running on Linux | start the backend inside WSL2 |
| `lsusb` | `usbutils` installed | `sudo apt install -y usbutils` |
| `usb_enumeration` | `/sys/bus/usb/devices` exists | attach the device via usbipd |
| `libusb` | runtime `libusb-1.0.so.0` **and** dev headers (`libusb-1.0/libusb.h`) | `sudo apt install -y libusb-1.0-0-dev` |
| `ker_cli` | `openarm-ker-cli` on `PATH` | install the data-collection environment / `openarm_ker` |
| `python_env` | interpreter ≥ the required version | — |
| `udev_rule` | a rule matching `idVendor 303a` under `/etc/udev/rules.d` or `/usr/lib/udev/rules.d`, ideally with `MODE="0666"` | install the documented rule below |
| `device_permissions` | the device node is readable+writable by this process | udev rule + replug |

The documented udev rule grants unprivileged USB access to the M5Stack SoM in
the KER:

```bash
echo 'SUBSYSTEM=="usb", ATTRS{idVendor}=="303a", MODE="0666"' | \
  sudo tee /etc/udev/rules.d/99-m5stack.rules
sudo udevadm control --reload-rules && sudo udevadm trigger
```

Mirality only ever **checks** this rule; installing it needs `sudo` and stays a
manual step. Nothing in the backend requests or stores a sudo password, and no
privileged command runs at startup.

## 4. Ping (`POST /api/ker/ping`)

Runs `openarm-ker-cli ping` through the process manager and parses the output
from the upstream `openarm_ker.cli` format:

```
OpenArm KER   USB 303a:4002
Firmware v1.0.0   Hardware KER-v1.0.0   Updated 2025-01-01
Stream: 34 bytes/packet
  ch 1  angle ...
```

The result (`KerPingResult`) carries exit code, duration, parsed usb id /
firmware / hardware / packet size, `firmware_matches` against the expected
`v1.0.0`, and a `fields` list. Unparseable lines are kept in `raw`-style fields
rather than guessed at — a ping is only `ok` when the CLI exits 0 and identifies
the device. **A visible USB device is never reported as connected without a
successful ping.** Ping is refused with 409 while the managed stream holds the
device.

## 5. Streaming (`POST /api/ker/stream/start` · `/stop`)

`start` launches exactly one managed `openarm-ker-cli stream` (name
`ker-stream`); a second `start` answers 409. Starting first re-runs USB
detection and requires: Linux platform, device `303a:4002` present, device node
accessible by this process, and `openarm-ker-cli` on `PATH` — otherwise 503
with the reason. stdout
is piped — the CLI's full-screen TUI only runs on a TTY — and read line by line
via the process manager's line callbacks; stderr is captured into
`stderr_tail`.

Parsed non-TTY lines look like:

```
100.2Hz recv=1234 lost=0 badsum=0 angles=['0.00', '1.23', ..., 'nan']
```

Each frame becomes a `KerFrame`: `rate_hz`, `received`, `lost`,
`checksum_errors`, and 16 `channels`. Channels follow the documented KER
layout — **right arm encoder IDs 1–8, left arm 9–16, channel 8 of each arm is
the gripper trigger (J8)** — labelled `J1..J7`/`GRIP`, `angle_deg` in degrees,
`'nan'` angles as `null`. Unparseable lines are retained and counted, never
turned into fake readings.

> These are **leader-side KER measurements**, not follower robot joint
> telemetry.

The process watcher marks the stream `FAILED` (phase `lost`) if the process
exits without a stop request, keeps the exit code and stderr tail, and a
periodic tick marks frames `stale` after `STALE_AFTER_S` without data. `stop`
sends a clean terminate through the process manager; `aclose()` stops the
process on backend shutdown.

**Manual activation:** per the KER documentation, encoder streaming starts on
the device by pressing the green button on the KER display. While the process
runs but no frames have arrived, the phase is `stream_idle` and the dashboard
shows this instruction.

## 6. Telemetry to the frontend

`KERService` publishes one `KerStatus` snapshot (USB status + ping result +
stream status + latest `KerFrame`) through an `asyncio.Condition`, exactly like
`ConnectionMonitor`. `GET /api/ker/status` returns the current snapshot without
issuing any device command; `/ws/ker` sends a `{"type":"ker_snapshot","status":…}`
message on connect and on every change. The frontend mirrors the hardware
store: `lib/ker-store.ts` loads REST state, follows the socket, reconnects
every 3 s, and `components/ker/ker-device-card.tsx` renders it on the dashboard.

## 7. Common errors

| Symptom | Likely cause | Fix |
|---|---|---|
| `not_detected`, `usb_bus_visible: false` | no USB device attached to WSL | usbipd bind + attach (see §2) |
| detected in Windows, not in WSL | device not forwarded | `usbipd attach --wsl` |
| `permission_denied` | udev rule missing/not reloaded | install rule, `udevadm trigger`, replug |
| `dependencies_missing` | `openarm-ker-cli`/`libusb-1.0-0-dev` missing | install per diagnostics hints |
| ping `ok: false`, `timed_out` | device held by another process, or not responding | close other sessions, re-attach |
| `stream_idle` forever | device waiting for the green button | press the KER's green button |
| `lost` | stream process crashed | check `stream.stderr_tail`, restart |
| 409 on ping | stream process holds the device | stop the stream first |

## 8. Safe vs. forbidden commands

Authorized for this subsystem: `lsusb`, sysfs reads, `openarm-ker-cli ping`,
`openarm-ker-cli stream`, udev rule *inspection*.

Never issued by Mirality (and blocked by the process manager's approved list /
provider guards):

- `openarm-can-cli monitor` / `diagnose` — both call `enable_all()` (torque ON).
- `openarm-can-cli enable`, `set_zero`, `write_param`, `discover`,
  `can_configure` — actuation/configuration.
- `usbipd` — Windows-side attach state is the operator's decision.
- Any `openarm-ker-cli` subcommand other than `ping`/`stream`, and any
  `sudo` command.

## 9. Verified vs. unverified

**Verified by automated tests (mocks only):** sysfs/lsusb detection paths and
failure modes, permission checks, dependency check outcomes, ping parsing
(success/failure/timeout/malformed), stream start/dedup/crash/stale/stop,
snapshot publication, all REST + WebSocket endpoints, and the frontend store.
Parsers follow the upstream `openarm_ker.cli` source (output formats
reconstructed from `cli.py`, not captured hardware output).

**NOT verified against physical hardware:** in this WSL2, `openarm-ker-cli` is
not installed, `usbipd-win` is not installed, and no `303a:4002` device has
been attached. Real ping/stream output may differ from the parsed format;
the first run against an attached device should compare `stderr_tail` / raw
lines with `app/ker/parser.py`.
