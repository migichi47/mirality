# Robot state & telemetry

Mirality separates four concepts that are easy to conflate:

| Concept | Values | Source of truth |
|---|---|---|
| **Connection** | `connecting` / `connected` / `partial` / `disconnected` / `unknown` | motor communication checks |
| **Operational** | `idle` / `initializing` / `ready` / `operating` / `paused` / `fault` / `emergency_stopped` / `unknown` | provider readiness |
| **Calibration** | `calibrated` / `uncalibrated` / `calibrating` / `calibration_required` / `unknown` | provider readiness |
| **Telemetry** | positions, velocities, torques, temperatures… | provider `read_telemetry()` |

A connected robot is **not** necessarily calibrated, enabled or safe to move;
`unknown` never means healthy.

## API surface

| Endpoint | Content |
|---|---|
| `GET /api/hardware/status` | connection summary (unchanged contract, extended fields) |
| `GET /api/hardware/diagnostics` | the 10 independent checks |
| `GET /api/robot/state` | connection + operational + calibration + counts |
| `GET /api/robot/telemetry` | full frame: motors, CAN, KER, cameras, gripper, EE, sim time |
| `GET /api/robot/motors` | motors array only |
| `GET /api/robot/cameras` | cameras array only |
| `GET /api/robot/can` | CAN telemetry only |
| `GET /api/simulation/status` | MuJoCo engine state (409 outside `mujoco` mode) |
| `WS /ws/hardware` | connection snapshots every `HARDWARE_CHECK_INTERVAL` (3 s) |
| `WS /ws/telemetry` | telemetry frames every `1/MIRALITY_TELEMETRY_HZ` (default 10 Hz) |

Every motor value carries `source`: `simulated`, `physical` or
`unavailable`, plus `last_feedback_at`. A `null` field means *not measured* —
never shown as zero.

## Per-motor fields

`id`, `joint` (J1–J7, `J8 (gripper)`), `detected`, `responding`, `enabled`,
`position_rad`, `velocity_rad_s`, `acceleration_rad_s2`, `torque_nm`,
`control` (commanded target), `temperature_mos_c`, `temperature_rotor_c`,
`fault`, `last_feedback_at`, `source`.

## What is available per provider

| Field | `simulation` (mock) | `mujoco` | `hardware` |
|---|---|---|---|
| position / velocity | sine-wave synthetic | real `qpos`/`qvel` | **null** (see below) |
| acceleration | null | real `qacc` | null |
| torque | synthetic | `qfrc_actuator` | null |
| control target | null | ramped ctrl value | null |
| temperature | synthetic | **null** (not simulated) | null |
| enabled | `false` (disarmed) | true while stepping | **null** — unreadable |
| gripper open fraction | derived | derived from finger joint | null |
| EE position / contacts / sim time | null | real | null |
| CAN state/bitrate | synthetic | n/a (skipped) | `ip -details` sysfs + CLI |
| KER stream | synthetic | n/a | `openarm-ker-cli stream` probe |
| camera presence | synthetic | unknown (virtual cams not wired) | `/dev/...` node presence |

## Why physical joint telemetry is still null

`openarm-can-cli monitor` and `diagnose` call `enable_all()` — torque ON —
before sampling (verified in `openarm_can` source, `monitor_motor_status_commands.cpp`
and `diagnose_commands.cpp`). Reading positions safely instead needs the
`openarm_can` Python bindings (`refresh_all()`) or a running Dora dataflow
that already streams state. Neither is integrated yet; until then the API
reports `null`, not fabricated numbers.

## KER telemetry

`present` (USB 303a:4002 or sysfs entry), `streaming` (real encoder frames
decoded during the 3 s `stream` window), `rate_hz`, `channels`,
`last_data_at`. The KER is a *leader*: its state never contributes to robot
`connection`.

## Camera telemetry

`present` (device node exists), `streaming`, `fps`, `last_frame_at`. Frame
capture is not implemented — `streaming`/`fps` stay `null` on all providers.

## CAN telemetry

`exists`, `up`, `state`, `fd`, `bitrate`, `data_bitrate`, `restart_ms`,
`last_success_at` (last successful motor communication). All from sysfs /
`ip -details -json` — no `discover`/`can_configure` is ever run automatically
(they reconfigure the interface).

## Rates

- Connection checks: `HARDWARE_CHECK_INTERVAL` (3 s), probes rate-limited by
  `HARDWARE_PROBE_INTERVAL` (60 s) or `POST /api/hardware/refresh`.
- Telemetry frames: `MIRALITY_TELEMETRY_HZ` (10 Hz default, 1–60 Hz).
  `read_telemetry()` is cheap on every provider — mock regenerates values,
  mujoco copies a snapshot, hardware returns the last probe's data.
