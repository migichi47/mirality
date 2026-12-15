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
