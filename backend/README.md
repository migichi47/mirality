# Mirality Core (backend) — v0.1

Local Python service that sits between the Mirality dashboard (Next.js) and the
OpenArm 2.0 hardware. It **observes** hardware connections, reports them over
REST and WebSocket, streams telemetry — and can run a **virtual OpenArm in
MuJoCo** (`MIRALITY_MODE=mujoco`, see `docs/simulation.md`). It never commands
the physical robot.

```
Next.js dashboard ──HTTP/WS──► Mirality Core (FastAPI, inside WSL2 Ubuntu)
                                 ├─ ConnectionMonitor   one shared read-only check loop
                                 ├─ HardwareProvider    mock │ openarm
                                 └─ ProcessManager      approved external tools only
                                        └─► ip, openarm-can-cli, openarm-ker-cli ─► CAN / USB
```

Deployment assumptions (fixed in config, anything else is rejected at startup):
`ROBOT=pedestal`, `LEADER=ker`, one arm on one CAN interface (motor IDs 1–8),
two in-gripper Arducam cameras, localhost only.

## Requirements

- Windows with WSL2 **Ubuntu 22.04** (the backend runs inside WSL).
- [`uv`](https://docs.astral.sh/uv/) inside WSL. It downloads Python 3.12 itself
  (Ubuntu 22.04 ships 3.10).
- Node.js for the frontend (on Windows).

## Install and run (PowerShell)

One-time, install `uv` in WSL:

```powershell
wsl -d Ubuntu-22.04 -- bash -lc "curl -LsSf https://astral.sh/uv/install.sh | sh"
```

Start the backend (simulation mode is the default). The first start creates the
virtualenv in `~/.venvs/mirality-core` inside WSL:

```powershell
cd C:\Users\Elitebook\HyperDesktop\CODES\mirality\backend
wsl -d Ubuntu-22.04 -- bash -lc "./run.sh serve"
```

Start the frontend in a second terminal:

```powershell
cd C:\Users\Elitebook\HyperDesktop\CODES\mirality
npm run dev
```

Open <http://localhost:3000/dashboard>. The backend listens on
<http://127.0.0.1:8765> (interactive API docs at `/docs`).

Other modes:

```powershell
# MuJoCo simulation: a virtual OpenArm you can move from the dashboard
wsl -d Ubuntu-22.04 -- bash -lc "MIRALITY_MODE=mujoco ./run.sh serve"

# real hardware (never falls back to simulation)
wsl -d Ubuntu-22.04 -- bash -lc "MIRALITY_MODE=hardware ./run.sh serve"

# simulated degraded hardware, for UI work
wsl -d Ubuntu-22.04 -- bash -lc "MIRALITY_SIM_SCENARIO=partial ./run.sh serve"
wsl -d Ubuntu-22.04 -- bash -lc "MIRALITY_SIM_SCENARIO=disconnected ./run.sh serve"
```

Run the tests (no hardware needed):

```powershell
wsl -d Ubuntu-22.04 -- bash -lc "./run.sh test"
```

## Configuration

All configuration is environment variables. An invalid value stops the service
with exit code 2; it is never replaced by a default.

| Variable | Default | Meaning |
|---|---|---|
| `MIRALITY_MODE` | `simulation` | `simulation`, `hardware` (alias `real`) or `mujoco` (MuJoCo sim) |
| `ROBOT` | `pedestal` | only `pedestal` is accepted |
| `LEADER` | `ker` | only `ker` is accepted |
| `CAN_INTERFACE` | `can0` | SocketCAN interface of the arm |
| `HARDWARE_CHECK_INTERVAL` | `3` | seconds between monitoring cycles |
| `HARDWARE_PROBE_INTERVAL` | `60` | seconds between the expensive probes (motor register read, KER stream) |
| `MIRALITY_ACTIVE_PROBES` | `true` | `false` = never talk to motors/KER; their checks report `unknown` |
| `MIRALITY_SIM_SCENARIO` | `healthy` | `healthy`, `partial`, `disconnected` (simulation only) |
| `CAMERA_RIGHT_DEVICE` / `CAMERA_LEFT_DEVICE` | `/dev/camera_wrist_right` / `_left` | camera device nodes |
| `CAN_ADAPTER_USB_ID` | – | `vendor:product` of the USB-to-CAN adapter, to recognise it before its driver binds |
| `MIRALITY_HOST` / `MIRALITY_PORT` | `127.0.0.1` / `8765` | bind address (8000 is avoided: the Dora data-collection UI uses it) |
| `MIRALITY_CORS_ORIGINS` | `http://localhost:3000,http://127.0.0.1:3000` | origins allowed for REST and WebSocket |
| `MIRALITY_LOG_LEVEL` / `MIRALITY_LOG_FORMAT` | `INFO` / `json` | structured logs on stderr (`text` for reading by eye) |
| `MIRALITY_COMMAND_TIMEOUT` | `5` | seconds for a quick external command |
| `MIRALITY_TELEMETRY_HZ` | `10` | `/ws/telemetry` publish rate (1–60 Hz) |
| `MIRALITY_PHYSICAL_CAN_REFRESH` | `true` | `false` = passive SocketCAN listener when an external controller owns the bus |
| `MIRALITY_PHYSICAL_CAN_STALE_AFTER` | `1.0` | seconds before measured physical feedback is marked stale |
| `MIRALITY_SIM_MAX_JOINT_SPEED` | `1.0` | rad/s limit for simulated joint target ramps |

Frontend: `NEXT_PUBLIC_MIRALITY_API_URL` (default `http://127.0.0.1:8765`).

## Layout

```
app/
  main.py                    app factory, lifespan, CORS
  api/health.py              GET /api/health, GET /api/processes
  api/hardware.py            /api/hardware/*, /ws/hardware
  api/ker.py                 /api/ker/*, /ws/ker — KER leader device management
  api/leaders.py             /api/leaders — known leader devices
  core/config.py             validated environment configuration
  core/logging.py            JSON / text structured logging
  hardware/base.py           HardwareProvider + SimulationCapable interfaces
  hardware/mock_provider.py  simulated OpenArm + KER + cameras
  hardware/openarm_provider.py  real hardware, read-only
  hardware/physical_can.py      read-only SocketCAN STATE observer
  hardware/mujoco_provider.py   MuJoCo physics simulation provider
  ker/                       KER subsystem: CLI parsers, USB/dependency checks, KERService
  leaders/                   leader abstraction and KER projection
  simulation/engine.py       threaded MuJoCo stepper (openarm-mujoco model)
  services/connection_monitor.py  shared check loop, status derivation
  services/telemetry_service.py   shared telemetry publisher (10 Hz default)
  services/hardware_manager.py    provider selection, wiring
  services/process_manager.py     approved, shell-free process execution
  schemas/                   Pydantic request/response models
tests/                       no hardware required (mujoco tests run real physics)
docs/api.md                  API reference
docs/ker.md                  KER device management (USB passthrough, ping, stream)
docs/simulation.md           MuJoCo simulation guide
docs/telemetry.md            robot state & telemetry model
docs/wsl2-can.md             WSL2 / SocketCAN / usbipd investigation
```

## Connection model

Ten independent checks, each with `status` (`pass`, `fail`, `unknown`,
`skipped`, `pending`), a message, an error, a hint, `checked_at` and
`last_success_at`:

`backend`, `can_adapter`, `can_interface`, `can_state`, `motor_discovery`,
`motor_communication`, `leader_device`, `leader_streaming`, `camera_right`,
`camera_left`.

Robot connection is derived from motor communication only:

| State | Meaning |
|---|---|
| `connected` | CAN interface up **and** all 8 motors answered |
| `partial` | CAN interface up, some but not all motors answered |
| `disconnected` | no interface, interface down / bus-off, or no motor answered |
| `connecting` | first checks have not finished |
| `unknown` | it could not be verified (tool missing, probes disabled) |

An attached adapter or an UP interface alone is never `connected`.
`calibrated` and `enabled` are separate readiness fields; `null` means "not
determinable", which is what real hardware mode reports today.

Cheap checks (sysfs, `ip link`) run every cycle. The motor register read and the
KER stream probe run every `HARDWARE_PROBE_INTERVAL`, when the bus/device first
appears, or on `POST /api/hardware/refresh`.

## Simulation vs. physical hardware

| | Simulation (`mock`) | MuJoCo (`mujoco`) | Hardware (`openarm`) |
|---|---|---|---|
| Service, REST, WebSocket, dashboard | works, verified | works, verified | works, verified with nothing attached |
| Status values | synthetic, flagged `simulated: true` everywhere | real physics, flagged simulated | observed; never synthetic |
| Motors | 8 simulated joints with sine-wave telemetry | 8 real `qpos/qvel/qacc/torque` from `mj_step` | answered / not answered only (no telemetry yet) |
| Commands | none | joint targets, gripper, lift/home, pause/reset/stop | none — monitoring stays read-only |
| Calibrated / enabled | `false` / `false` | `calibrated` / enabled while stepping | `null` (unknown) |
| Tested against a real robot | n/a | n/a | **no** |

What has actually been run in hardware mode: the service inside this PC's WSL2
with no adapter, KER or cameras attached. It reported every device missing with
the reason, robot `disconnected`, `simulated: false`. Everything beyond that in
`openarm_provider.py` is covered only by tests that use a fake sysfs tree and
CLI output reconstructed from the upstream sources.

## Safety

Monitoring is read-only. The service never enables torque, calibrates, runs a
demo, changes IDs or baudrates, or writes motor parameters. Simulation
commands live behind a separate interface (`SimulationCapable`) implemented
only by the MuJoCo provider — in `hardware` and `simulation` modes every
`/api/simulation/*` endpoint answers 409, and the engine has no code path to
CAN, USB or OpenArm tools. Specifically:

- **`openarm-can-cli monitor` and `diagnose` are not used.** In the upstream
  source (`openarm_can`, `setup/cli/commands/monitor_motor_status_commands.cpp`
  and `diagnose_commands.cpp`, commit `9850573`) both call `enable_all()` —
  torque ON — before sampling and `disable_all()` afterwards. They are not safe
  for automatic status checks, so there is no live motor telemetry in hardware
  mode yet.
- **`discover` and `can_configure` are not used.** Both reconfigure the CAN
  interface through `sudo ip link set`. They are operator actions.
- Motor presence is verified with `openarm-can-cli -i <iface> show_param`, which
  only sends register read requests.
- The provider refuses to build any other `openarm-can-cli` subcommand, and a
  test asserts no forbidden subcommand is ever issued.
- The process manager only launches executables on an approved list (`ip`,
  `lsusb`, `openarm-can-cli`, `openarm-ker-cli`), always as an argument list,
  never via a shell. The only physical-hardware POST endpoints are
  `POST /api/hardware/refresh` (re-runs the read-only checks) and the KER
  endpoints `/api/ker/detect`, `/api/ker/ping`, `/api/ker/stream/start`,
  `/api/ker/stream/stop` — detection is read-only, and the only KER commands
  ever issued are the documented `openarm-ker-cli ping` and `stream`
  (see `docs/ker.md`). `/api/leaders` only reports the observed KER leader.
  The `/api/simulation/*` endpoints exist only in `mujoco` mode and only
  command the virtual model.

## Remaining blockers for real OpenArm integration

1. **SocketCAN in WSL2 with the actual adapter is unproven.** The kernel modules
   exist on this PC, but `usbipd-win` is not installed and no adapter has been
   attached. See `docs/wsl2-can.md`.
2. **The USB-to-CAN adapter model is unknown**, so its driver and CAN-FD support
   under WSL2 cannot be judged yet.
3. **OpenArm tools are not installed in WSL** (`openarm-can-cli`,
   `openarm-ker-cli`). Whether the `ppa:openarm/main` packages install on
   Ubuntu 22.04 has not been tried; the OpenArm data-collection docs target
   Ubuntu 24.04.
4. **Output parsers are unverified against hardware.** `show_param` and
   `openarm-ker-cli stream` parsing follows the upstream source code, not
   captured real output.
5. **Probes may disturb a running session.** `show_param` shares the CAN bus,
   and `openarm-ker-cli stream` claims the KER's USB interface and sends it a
   standby command. If a Dora teleop dataflow is running outside Mirality, set
   `MIRALITY_ACTIVE_PROBES=false`. Pausing probes automatically while a managed
   dataflow runs is not built yet.
6. **No safe live telemetry.** Reading position/temperature without enabling
   torque needs the `openarm_can` Python bindings (`refresh_all`) or a Dora
   node; neither is integrated.
7. **Calibration and torque state cannot be read** yet.
8. **Camera check is presence-only.** It tests that the device node exists, not
   that frames arrive, and it assumes udev symlinks named
   `/dev/camera_wrist_right|left`.
9. **`sudo` for CAN setup.** `can_configure` needs root; in this WSL it asks
   for a password, so bringing the interface up is still a manual step.
10. **Packaging** (installer, `mirality` launcher command) is not started.
