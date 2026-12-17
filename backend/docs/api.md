# Mirality Core API reference (v0.1)

Base URL: `http://127.0.0.1:8765`. JSON everywhere. Timestamps are ISO 8601 UTC.
An interactive version generated from the code is served at `/docs`
(OpenAPI at `/openapi.json`).

No endpoint enables, moves, calibrates or reconfigures the robot.

Requests from browsers are limited to `MIRALITY_CORS_ORIGINS`.

## GET /api/health

Backend availability, version and operating mode.

```json
{
  "status": "ok",
  "service": "mirality-core",
  "version": "0.1.0",
  "mode": "simulation",
  "simulated": true,
  "uptime_s": 14.4,
  "time": "2026-12-15T14:10:41.384033Z"
}
```

## GET /api/hardware/status

Summary of the latest monitoring cycle.

```json
{
  "mode": "simulation",
  "simulated": true,
  "provider": "mock",
  "robot": {
    "name": "OpenArm 2.0",
    "type": "pedestal",
    "connection": "connected",
    "can_interface": "can0",
    "motors": {
      "expected": 8,
      "detected": 8,
      "responding_count": 8,
      "responding": true,
      "missing_ids": []
    },
    "calibrated": false,
    "enabled": false
  },
  "leader": { "type": "ker", "connected": true, "streaming": true },
  "cameras": { "right": true, "left": true },
  "cycle": 5,
  "updated_at": "2026-12-15T14:10:39.035503Z"
}
```

| Field | Notes |
|---|---|
| `mode` | `simulation` or `hardware` |
| `simulated` | `true` means every value is synthetic. A simulated `connected` is not a physical connection. |
| `provider` | `mock` or `openarm` |
| `robot.connection` | `connected`, `partial`, `disconnected`, `connecting`, `unknown` |
| `robot.motors.responding` | `true` only if all expected motors answered; `null` if not verified |
| `robot.calibrated`, `robot.enabled` | readiness, separate from connection; `null` = not determinable |
| `leader.*`, `cameras.*` | `true`, `false`, or `null` when not verified |
| `cycle` | monitoring cycle counter; `0` before the first cycle |

## GET /api/hardware/diagnostics

Every individual check, plus per-motor state.

```json
{
  "mode": "hardware",
  "simulated": false,
  "provider": "openarm",
  "robot_connection": "disconnected",
  "checks": [
    {
      "id": "can_interface",
      "label": "CAN interface",
      "status": "fail",
      "message": "CAN interface can0 does not exist",
      "error": "/sys/class/net/can0 not found",
      "hint": "The adapter is not attached or its SocketCAN driver is not loaded. Check `ip link show` and see backend/docs/wsl2-can.md.",
      "simulated": false,
      "checked_at": "2026-12-15T14:11:20.473Z",
      "last_success_at": null,
      "duration_ms": 0.1,
      "details": {}
    }
  ],
  "motors": [],
  "tools": { "ip": true, "openarm-can-cli": false, "openarm-ker-cli": false },
  "cycle": 3,
  "updated_at": "2026-12-15T14:11:20.473618Z"
}
```

Check ids, always in this order: `backend`, `can_adapter`, `can_interface`,
`can_state`, `motor_discovery`, `motor_communication`, `leader_device`,
`leader_streaming`, `camera_right`, `camera_left`.

Check `status`:

| Value | Meaning |
|---|---|
| `pass` | verified working |
| `fail` | verified not working; see `error` and `hint` |
| `unknown` | could not be verified (tool missing, probing disabled) |
| `skipped` | not attempted because a prerequisite failed |
| `pending` | not run yet |

`last_success_at` keeps the time of the last `pass` even after later failures.
`details` is check-specific (for example `bitrate`, `data_bitrate`, `state` for
`can_state`; `usb_id`, `driver` for `can_adapter`).

`motors[]` entries: `id`, `joint` (`J1`…`J7`, `J8 (gripper)`), `detected`,
`responding`, `position_rad`, `velocity_rad_s`, `torque_nm`,
`temperature_mos_c`, `temperature_rotor_c`, `fault`. In hardware mode these
are read-only STATE feedback values when the physical CAN observer has decoded
a response; before the first response they are `null`, never zero.

`tools` reports which external programs were found (hardware mode).

## GET /api/hardware/config

Active configuration. Contains no credentials or host details.

```json
{
  "mode": "simulation",
  "simulated": true,
  "provider": "mock",
  "robot_name": "OpenArm 2.0",
  "robot_type": "pedestal",
  "leader_type": "ker",
  "can_interface": "can0",
  "expected_motor_ids": [1, 2, 3, 4, 5, 6, 7, 8],
  "check_interval_s": 3.0,
  "probe_interval_s": 60.0,
  "active_probes": true,
  "camera_devices": { "right": "/dev/camera_wrist_right", "left": "/dev/camera_wrist_left" },
  "sim_scenario": "healthy"
}
```

## POST /api/hardware/refresh

Runs one monitoring cycle immediately, including the rate-limited probes, and
returns the diagnostics body. Read-only towards the robot. In hardware mode it
can take several seconds (motor register read, 3 s KER stream window).

## GET /api/robot/status

Structured robot status — connection, measurement freshness, operational and
calibration state are distinct fields. `/api/robot/state` remains as a
compatibility alias.

```json
{
  "mode": "mujoco",
  "simulated": true,
  "provider": "openarm-mujoco",
  "source": "simulated",
  "measurement_state": "available",
  "measurement_error": null,
  "last_measured_at": "2026-12-15T15:31:55Z",
  "connection": "connected",
  "operational": "ready",
  "calibration_state": "calibrated",
  "enabled": true,
  "motors_responding": 8,
  "motors_expected": 8,
  "leader_streaming": false,
  "cameras": { "right": null, "left": null },
  "can_up": false,
  "updated_at": "2026-12-15T15:31:55Z"
}
```

`operational`: `idle`, `initializing`, `ready`, `operating`, `paused`,
`fault`, `emergency_stopped`, `unknown`.
`calibration_state`: `calibrated`, `uncalibrated`, `calibrating`,
`calibration_required`, `unknown`.
`measurement_state`: `not_checked`, `connecting`, `available`, `stale`,
`unavailable` or `error`. `last_measured_at` is the newest per-motor feedback
timestamp, not the time the REST response was generated.

## GET /api/robot/telemetry

Full telemetry frame (also the WS payload). `null` = not measured.

```json
{
  "mode": "mujoco",
  "source": "simulated",
  "captured_at": "2026-12-15T15:31:55Z",
  "measurement_state": "available",
  "measurement_error": null,
  "last_measured_at": "2026-12-15T15:31:55Z",
  "stale_after_s": 1.0,
  "connection": "connected",
  "operational": "operating",
  "motors": [
    {
      "id": 1, "joint": "J1", "detected": true, "responding": true,
      "enabled": true,
      "position_rad": 0.3001, "velocity_rad_s": 0.42, "acceleration_rad_s2": 3.1,
      "torque_nm": 0.82, "control": 0.31,
      "commanded_position_rad": 0.31, "position_error_rad": 0.0099,
      "temperature_mos_c": null, "temperature_rotor_c": null,
      "fault": null, "last_feedback_at": "2026-12-15T15:31:55Z",
      "source": "simulated"
    }
  ],
  "can": { "interface": "can0", "exists": null, "up": null, "...": "..." },
  "leader": { "type": "ker", "present": false, "streaming": null },
  "cameras": [ { "side": "right", "present": null, "streaming": null } ],
  "gripper": { "position_rad": -0.78, "open_fraction": 0.99 },
  "ee_position": [0.21, -0.15, 0.47],
  "sim_time_s": 42.1,
  "contacts": 2
}
```

## GET /api/robot/motors · /api/robot/cameras · /api/robot/can

The matching slices of the telemetry frame.

## GET /api/robot/diagnostics

The same shared hardware diagnostics object as `/api/hardware/diagnostics`,
exposed under the robot namespace for consumers of the robot API. It performs
no additional probing and never initializes a control session.

## GET /api/devices/readiness

Central workstation readiness built from the shared hardware monitor, KER
service, telemetry service and camera service. Device Setup, Dashboard,
Control Robot and LeRobot Record all consume this state instead of probing
devices independently.

```json
{
  "mode": "hardware",
  "simulated": false,
  "provider": "openarm",
  "updated_at": "2026-12-16T12:00:00Z",
  "overall_state": "partially_ready",
  "physical_observation": "ready",
  "teleoperation": "unavailable",
  "recording": "ready",
  "ker": { "id": "ker", "label": "KER Leader", "required": true,
           "state": "ready", "message": "…", "checks": [] },
  "can": { "id": "can", "label": "CAN-FD", "required": true,
           "state": "ready", "message": "…", "checks": [] },
  "follower": { "id": "follower", "label": "OpenArm Follower",
                "required": true, "state": "ready", "checks": [] },
  "cameras": { "id": "cameras", "label": "Cameras", "required": false,
               "state": "connected", "checks": [] },
  "controller": { "id": "controller", "label": "Teleoperation Controller",
                  "required": true, "state": "unavailable", "checks": [] },
  "camera_devices": [],
  "robot_connection": "connected"
}
```

Category states are `not_checked`, `not_detected`, `connecting`, `connected`,
`ready`, `stale`, `unavailable` and `error`. `overall_state` is
`not_configured`, `not_ready`, `partially_ready` or `ready`.

## POST /api/devices/refresh

Runs genuine backend checks now: one hardware-monitor cycle, KER diagnostics
and camera discovery. It returns the same `DeviceReadiness` body; it does not
change a status without checking the device.

## WebSocket /ws/devices

Pushes `{"type":"device_readiness","readiness":{…}}` whenever the central
snapshot changes (polled once per second server-side).

## GET /api/cameras

Configured and discovered cameras. Configured `/dev/camera_*` aliases are
authoritative roles; other `/dev/video*` nodes are identified by sysfs or
`/dev/v4l/by-*` identity and remain `unassigned` unless configured.

On WSL the inventory also includes cameras Windows reports (webcams, USB
cameras) via a read-only `Get-PnpDevice -Class CAMERA` query. These entries
have `role: "windows"`, `present: false`, `state: "unavailable"` and cannot be
selected or streamed until the device is attached to WSL with usbipd-win —
once passed through they appear as ordinary `/dev/video*` nodes.

The inventory always ends with `virtual_arm` (`role: "virtual_arm"`,
`device_path: "virtual://arm"`): an offscreen MuJoCo render of the OpenArm
pedestal scene, driven by the latest telemetry pose — live physics in mujoco
mode, measured CAN feedback in hardware mode. It needs no physical camera and
is previewable and selectable for recording like any detected camera;
selecting it produces an `observation.images.virtual_arm` video.

```json
{
  "backend_available": true,
  "backend_error": null,
  "updated_at": "2026-12-16T12:00:00Z",
  "cameras": [{
    "id": "wrist_right",
    "name": "Right wrist Arducam B0495",
    "role": "wrist_right",
    "device_path": "/dev/camera_wrist_right",
    "stable_id": "usb-…",
    "configured": true,
    "required": false,
    "present": true,
    "state": "detected",
    "streaming": false,
    "fps": null,
    "width": null,
    "height": null,
    "frame_count": 0,
    "last_frame_at": null,
    "error": null,
    "preview_url": "/api/cameras/wrist_right/preview.mjpeg"
  }]
}
```

Camera states are `missing`, `detected`, `connecting`, `streaming`, `stale`,
`error` and `unavailable` (visible to the host but not capturable from WSL).
A detected camera is not marked streaming until a real frame has been
received by the shared OpenCV capture.

## POST /api/cameras/refresh

Runs camera discovery immediately and returns `CameraSnapshot`.

## GET /api/cameras/{id}/preview · /preview.jpg · /preview.mjpeg

`/preview` returns a JSON body containing a base64 JPEG `data_url`,
`captured_at`, dimensions and frame sequence. `/preview.jpg` returns one JPEG.
`/preview.mjpeg` returns the multipart stream used by the recording page.
All three start the shared capture and return 404 when the camera cannot
produce a real frame; no placeholder image is generated.

## WebSocket /ws/cameras

Pushes the `CameraSnapshot` inventory as discovery and stream state changes.

## GET /api/control/mode

Current runtime provider state:

```json
{
  "active_mode": "mujoco",
  "startup_mode": "mujoco",
  "provider": "openarm-mujoco",
  "simulated": true,
  "switching": false,
  "can_control_physical": false,
  "teleoperation": { "state": "unavailable", "available": false,
                    "reason": "…", "faults": [] },
  "last_switch_at": null,
  "error": null
}
```

## POST /api/control/mode

Body: `{"mode":"mujoco"}` or `{"mode":"hardware"}`. Stops the old provider,
builds the new monitor/telemetry stack and returns `OperatingModeResponse`.
The legacy mock `simulation` startup mode is not selectable at runtime. The
physical provider never falls back to simulation. Switching returns **409**
while a recording session is active. This endpoint changes the state source
only; it does not send any robot command.

## GET /api/control/teleoperation · POST /start · POST /stop

Reports teleoperation readiness. `POST start` currently always returns **409**
because there is no verified physical follower controller; it also reports the
blocking device categories from central readiness. `POST stop` returns the
inactive session status. No endpoint can issue motor commands.

## GET /api/recording/devices

Devices genuinely discovered by the backend for recording:

```json
{
  "robots": [{
    "id": "openarm_mujoco",
    "label": "OpenArm MuJoCo",
    "source": "simulated",
    "provider": "openarm-mujoco",
    "available": true,
    "message": "robot telemetry is available"
  }],
  "cameras": ["CameraDevice objects"],
  "recording_backend_available": true,
  "recording_backend_error": null,
  "dataset_root": "…/data/recordings",
  "default_fps": 10
}
```

## GET /api/recording/root

Reports the fixed local dataset root. Recordings stay on the machine running
Mirality Core under `data/recordings/` (git-ignored); the root is not
user-configurable so every recording is retrievable from one place.

```json
{ "root": "…/backend/data/recordings", "writable": true, "free_bytes": 1234567890 }
```

## GET /api/recording/library

Scans the recording root and returns every dataset with its episodes and
video files — drives the Recordings page. Datasets are sorted newest first;
each episode lists one `videos[]` entry per camera stream with a relative
`url` for playback.

```json
{
  "root": "…/backend/data/recordings",
  "datasets": [{
    "name": "pick_place_red_cube",
    "path": "…/data/recordings/pick_place_red_cube",
    "codebase_version": "v2.1",
    "total_frames": 512,
    "fps": 10.0,
    "tasks": ["pick the red cube and place it in the bin"],
    "size_bytes": 48234496,
    "modified_at": "2026-12-17T10:00:00Z",
    "episodes": [{
      "index": 0,
      "name": "episode_000000",
      "length": 512,
      "tasks": ["pick the red cube and place it in the bin"],
      "videos": [{
        "key": "observation.images.virtual_arm",
        "camera": "virtual_arm",
        "url": "/api/recording/library/video/pick_place_red_cube/observation.images.virtual_arm/episode_000000",
        "size_bytes": 24117248
      }]
    }]
  }]
}
```

## GET /api/recording/library/video/{dataset}/{video_key}/{episode}

Streams one episode MP4 (`video/mp4`). `video_key` is the
`observation.images.<camera>` folder name and `episode` the file stem such as
`episode_000000`. Path segments containing separators or `..` are rejected
with **422**; missing files return **404**.

New recordings are written as H.264 via the bundled `imageio-ffmpeg` binary
(OpenCV falls back to mp4v only if ffmpeg is missing). Legacy mp4v files are
transcoded once to a cached `<episode>.playback.mp4` on first request so they
also play in browsers.

## POST /api/recording/sessions

Creates a session. Body:

```json
{
  "name": "pick and place demo",
  "task": "pick and place",
  "device_id": "openarm_follower",
  "camera_ids": ["wrist_right", "wrist_left"],
  "dataset_name": "openarm_demonstrations",
  "fps": 10
}
```

Camera ids must already exist in camera discovery. Names are validated against
path traversal. Returns `RecordingSession` (`configured` state).

## POST /api/recording/sessions/{id}/validate

Verifies the video/Parquet backend, writable storage and free space, current
robot telemetry, and that every selected camera actually produces a frame.
Returns `RecordingValidation`; the session becomes `ready` or `failed`.

## POST /api/recording/sessions/{id}/start · /stop

`start` re-validates and begins synchronized sampling. `stop` cancels sampling,
closes all video writers, writes the Parquet episode and LeRobot metadata and
returns the final session. Reused camera frames and stale/reused robot samples
are counted explicitly.

## GET /api/recording/sessions · /sessions/{id} · /history

Session state and finalized dataset history. Datasets follow LeRobot v2.1:

```
data/chunk-000/episode_000000.parquet
videos/chunk-000/observation.images.<camera>/episode_000000.mp4
meta/info.json
meta/tasks.jsonl
meta/episodes.jsonl
meta/episodes_stats.jsonl
```

## GET /api/simulation/status

MuJoCo engine state. **409** when the backend is not in `mujoco` mode.

```json
{
  "active": true, "state": "running",
  "scene": "pedestal", "model": "openarm_v2_pedestal", "arm": "right",
  "sim_time_s": 42.1, "physics_hz": 1000, "realtime_rate": 1960,
  "contacts": 0, "targets": [0, 0, 0, 1.5708, 0, 0, 0, 0],
  "limits": [{"joint": "J1", "min": -1.396, "max": 3.491}, "…8 total"],
  "actions": ["lift", "home"], "error": null, "simulated": true
}
```

## POST /api/simulation/command · /targets · /gripper · /action

Commands for the virtual robot only — 409 in `simulation`/`hardware` mode.

- `command`: `{"action": "start"|"pause"|"resume"|"reset"|"stop"}`
- `targets`: `{"targets": [8 finite floats in rad]}` — 422 outside model limits
- `gripper`: `{"action": "open"|"close"}` or `{"position": -0.785..0.0}`
- `action`: `{"name": "lift"|"home"}`

All return `{ok, message, status}`.

## WebSocket /ws/telemetry

Like `/ws/hardware`, but streams `{"type":"robot_telemetry","telemetry":{…}}`
at `MIRALITY_TELEMETRY_HZ` (default 10 Hz).

## GET /api/processes

External processes currently supervised by the process manager. Read-only;
empty in v0.1 because no workflow starts long-running processes yet.

```json
{ "processes": [] }
```

## WebSocket /ws/hardware

Sends the current snapshot on connect, then one message after every monitoring
cycle (every `HARDWARE_CHECK_INTERVAL` seconds). All clients share one
monitoring loop. The server ignores anything the client sends. Connections with
an `Origin` outside `MIRALITY_CORS_ORIGINS` are refused.

```json
{
  "type": "hardware_snapshot",
  "status": { "...": "same body as GET /api/hardware/status" },
  "diagnostics": { "...": "same body as GET /api/hardware/diagnostics" }
}
```

## GET /api/ker/status

Current known KER leader-device state. Issues no device commands — it returns
the last snapshot built by `KERService` from detection, ping, and the managed
stream.

```json
{
  "device": "openarm-ker", "leader": "ker", "phase": "connected",
  "usb": {
    "checked": true, "platform_linux": true, "usb_bus_visible": true,
    "lsusb_available": true, "lsusb_saw_device": true,
    "device": { "usb_id": "303a:4002", "dev_node": "/dev/bus/usb/001/003",
                "accessible": true, "...": "..." },
    "attached_usb_ids": ["303a:4002"], "hint": null, "...": "..."
  },
  "ping": { "attempted": true, "ok": true, "firmware": "v1.0.0",
            "hardware": "KER-v1.0.0", "firmware_matches": true, "...": "..." },
  "stream": { "state": "stopped", "pid": null, "frames_received": 0,
              "stale": false, "...": "..." },
  "telemetry": null,
  "updated_at": "2026-12-16T06:00:00Z",
  "hint": "The KER answers. Start encoder streaming, then press the green button…"
}
```

`phase` is the coarse user-facing state: `not_checked`, `not_detected`,
`usb_detected`, `permission_denied`, `dependencies_missing`, `connected`
(ping succeeded), `streaming`, `stream_idle` (running, no frames — press the
KER's green button), `stopped`, `lost`, `error`.

## GET /api/ker/diagnostics

Dependency, USB, permission and CLI checks (all read-only, none privileged):
`platform`, `lsusb`, `usb_enumeration`, `libusb`, `ker_cli`, `python_env`,
`udev_rule`, `device_permissions`, plus `setup_notes` with remediation steps.
`windows_usb_state` is always `"unknown"` — the backend cannot inspect Windows.

## POST /api/ker/detect

Re-runs USB detection (sysfs scan + `lsusb` + device-node permissions) and
returns the updated `KerStatus`. Never binds or attaches anything.

## POST /api/ker/ping

Runs `openarm-ker-cli ping` and returns `KerPingResult` (exit code, duration,
firmware/hardware versions, `ok`, `error`). **409** while the managed stream
holds the device. A visible USB device is never "connected" without `ok: true`.

## POST /api/ker/stream/start · /stop

Start/stop the single managed `openarm-ker-cli stream` process. `start`
re-runs detection and requires Linux + device present + node accessible +
CLI installed (**503** otherwise, **409** if already running, **503** if the
process exits immediately). `stop` answers **409** when nothing is running.
Both return `KerStreamStatus`.

## WebSocket /ws/ker

Sends `{"type":"ker_snapshot","status":{…KerStatus}}` on connect and after
every state change (detection, ping, stream state, each parsed encoder frame).
Same origin rules as `/ws/hardware`.

`status.telemetry` is the latest `KerFrame`: `rate_hz`, `received`, `lost`,
`checksum_errors`, and 16 `channels` — leader-side KER encoder measurements
(right arm IDs 1–8, left arm 9–16, channel 8 = gripper trigger), `angle_deg`
in degrees, `null` when unavailable. These are **not** follower robot joint
positions.

## Frontend usage

`lib/mirality-api.ts` holds the types and request functions.
`lib/hardware-store.ts`, `lib/telemetry-store.ts`, `lib/ker-store.ts` and
`lib/device-store.ts` load initial state over REST, follow their WebSockets and
reconnect when the backend is unreachable. Device Setup and the Dashboard use
`components/devices/use-device-readiness.ts`; Control Robot additionally uses
`/api/control/mode`; LeRobot Record uses `/api/cameras` and `/api/recording/*`.
