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
`temperature_mos_c`, `temperature_rotor_c`, `fault`. Telemetry fields are
populated in simulation only; in hardware mode they are `null`.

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

## GET /api/robot/state

Structured robot state — connection, operational and calibration state are
distinct fields.

```json
{
  "mode": "mujoco",
  "simulated": true,
  "provider": "openarm-mujoco",
  "source": "simulated",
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

## GET /api/robot/telemetry

Full telemetry frame (also the WS payload). `null` = not measured.

```json
{
  "mode": "mujoco",
  "source": "simulated",
  "captured_at": "2026-12-15T15:31:55Z",
  "connection": "connected",
  "operational": "operating",
  "motors": [
    {
      "id": 1, "joint": "J1", "detected": true, "responding": true,
      "enabled": true,
      "position_rad": 0.3001, "velocity_rad_s": 0.42, "acceleration_rad_s2": 3.1,
      "torque_nm": 0.82, "control": 0.31,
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

## Frontend usage

`lib/mirality-api.ts` holds the types and request functions,
`lib/hardware-store.ts` loads the initial state over REST, follows the
WebSocket and reconnects every 3 s when the backend is unreachable, and
`components/hardware/use-hardware.ts` exposes it to components.
