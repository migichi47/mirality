# Mirality Core (backend) — v0.1

Local Python service that sits between the Mirality dashboard (Next.js) and the
OpenArm 2.0 hardware. It **observes** hardware connections, reports them over
REST and WebSocket, streams telemetry — and can run a **virtual OpenArm in
MuJoCo** (`MIRALITY_MODE=mujoco`, see `docs/simulation.md`). It never commands
the physical robot.

```
Next.js dashboard ──HTTP/WS──► Mirality Core (FastAPI, inside WSL2 Ubuntu)
                                 ├─ ConnectionMonitor   one shared read-only check loop
                                 ├─ HardwareProvider    mock │ mujoco │ openarm
                                 ├─ CameraService       shared OpenCV captures and discovery
                                 ├─ RecordingService    synchronized LeRobot episodes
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
| `CAMERA_RIGHT_DEVICE` / `CAMERA_LEFT_DEVICE` | `/dev/camera_wrist_right` / `_left` | configured wrist camera aliases |
| `CAMERA_HEAD_STEREO_DEVICE` / `CAMERA_CEILING_DEVICE` | unset | optional configured camera aliases |
| `MIRALITY_CAMERA_WIDTH` / `HEIGHT` / `FPS` | `960×600 @ 30` | requested UVC capture format |
| `MIRALITY_RECORDING_ROOT` | `data/recordings` | startup LeRobot dataset root; overrides a saved UI preference |
| `MIRALITY_CONFIG_DIR` | `$XDG_CONFIG_HOME/mirality` | local preference directory (`recording.json`) |
| `MIRALITY_RECORDING_FPS` | `10` | synchronized robot-state sampling and video rate |
| `MIRALITY_RECORDING_MIN_FREE_BYTES` | `524288000` | minimum free storage required before recording |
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
  api/devices.py             /api/devices/*, /ws/devices — central readiness
  api/cameras.py             /api/cameras/*, /ws/cameras — discovery and previews
  api/control.py             /api/control/* — runtime mode and teleop status
  api/recording.py           /api/recording/* — sessions, validation, history
  core/config.py             validated environment configuration
  core/logging.py            JSON / text structured logging
  hardware/base.py           HardwareProvider + SimulationCapable interfaces
  hardware/mock_provider.py  simulated OpenArm + KER + cameras
  hardware/openarm_provider.py  real hardware, read-only
  hardware/physical_can.py      read-only SocketCAN STATE observer
  hardware/mujoco_provider.py   MuJoCo physics simulation provider
  ker/                       KER subsystem: CLI parsers, USB/dependency checks, KERService
  leaders/                   leader abstraction and KER projection
  cameras/                   stable camera inventory + one capture per device
  recording/                 synchronized telemetry/camera sampling and v2.1 writer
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
| Motors | 8 simulated joints with sine-wave telemetry | 8 real `qpos/qvel/qacc/torque` from `mj_step` | measured STATE position/velocity/torque/temperature/fault via read-only SocketCAN observer |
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
  `lsusb`, `openarm-can-cli`, `openarm-ker-cli`, `powershell.exe`), always as
  an argument list, never via a shell. `powershell.exe` is only used for the
  read-only `Get-PnpDevice -Class CAMERA` inventory. Mutating endpoints are limited to read-only refreshes,
  KER management, provider selection, the guarded teleoperation request (which
  currently always reports unavailable), recording sessions, and MuJoCo-only
  simulation commands. None of them writes a motor command. `/api/leaders`
  only reports the observed KER leader.
- `POST /api/control/mode` swaps the telemetry provider between `mujoco` and
  `hardware`. The previous provider is closed before the new one opens its
  resources, so the SocketCAN observer never has two owners. Physical mode can
  never silently fall back to simulation.
- `/api/control/teleoperation/*` reports the missing verified controller and
  returns 409 on start. No joint, gripper, torque, calibration or zeroing
  endpoint exists for the physical robot.
- `CameraService` owns at most one OpenCV capture per camera; previews and
  recording share that capture instead of opening duplicate readers. It scans
  every `/dev/video*` node plus the Windows camera inventory (via WSL
  interop). Windows-only cameras are listed with state `unavailable` and are
  never selectable until the device is passed through with usbipd-win. A
  `virtual_arm` entry (`virtual://arm`) renders the pedestal scene offscreen
  from the latest telemetry pose — live physics in mujoco mode, measured
  feedback in hardware mode — and is recordable with no physical camera.
- `RecordingService` records robot telemetry and real camera frames. It is a
  data sink, not a control path.

## LeRobot recording

`RecordingService` writes LeRobot **v2.1** datasets locally under
`<recording_root>/<dataset_name>`. The effective root is reported by
`GET /api/recording/root`; `POST /api/recording/root` changes it after
validating an absolute, writable path and can persist it in the local
preference file. `MIRALITY_RECORDING_ROOT` remains a startup override:

```
data/chunk-000/episode_000000.parquet
videos/chunk-000/observation.images.<camera>/episode_000000.mp4
meta/info.json
meta/tasks.jsonl
meta/episodes.jsonl
meta/episodes_stats.jsonl
```

Each selected camera is one `observation.images.*` video feature in the same
episode. `observation.state` contains eight measured joint positions; `action`
contains commanded positions only when a genuine command source exists —
physical recordings currently use `NaN` rather than fabricated actions.
Sampling is timestamp-based, not frame-lockstep: reused camera frames and
stale/reused robot samples are counted on the session so synchronization
limitations are visible instead of being hidden.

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
6. **No verified physical controller.** The SocketCAN observer is intentionally
   read-only, so physical teleoperation and joint manipulation remain disabled
   until a controller implementation owns the follower safely.
7. **Calibration and torque state cannot be read** yet.
8. **Real cameras and WSL video passthrough are unverified.** Discovery uses
   configured `/dev/camera_*` aliases plus stable sysfs/by-id identity, and
   OpenCV verifies frames before preview/recording, but no Arducam has been
   attached during development.
9. **`sudo` for CAN setup.** `can_configure` needs root; in this WSL it asks
   for a password, so bringing the interface up is still a manual step.
10. **Packaging** (installer, `mirality` launcher command) is not started.
