# Robot state & telemetry

Mirality separates concepts that are easy to conflate:

| Concept | Values | Source of truth |
|---|---|---|
| **Connection** | `connecting` / `connected` / `partial` / `disconnected` / `unknown` | motor communication checks |
| **Operational** | `idle` / `initializing` / `ready` / `operating` / `paused` / `fault` / `emergency_stopped` / `unknown` | provider readiness |
| **Calibration** | `calibrated` / `uncalibrated` / `calibrating` / `calibration_required` / `unknown` | provider readiness |
| **Measurement** | `not_checked` / `connecting` / `available` / `stale` / `unavailable` / `error` | telemetry freshness and observer errors |
| **Telemetry** | positions, velocities, torques, temperatures… | provider `read_telemetry()` |

A connected robot is **not** necessarily calibrated, enabled or safe to move;
`unknown` never means healthy.

## API surface

| Endpoint | Content |
|---|---|
| `GET /api/hardware/status` | connection summary |
| `GET /api/hardware/diagnostics` | independent hardware checks |
| `GET /api/robot/status` | structured robot status, measurement state and last measured timestamp |
| `GET /api/robot/state` | compatibility alias for `/api/robot/status` |
| `GET /api/robot/telemetry` | latest full frame: motors, CAN, KER, cameras, gripper, EE, sim time |
| `GET /api/robot/diagnostics` | same shared diagnostics snapshot as `/api/hardware/diagnostics` |
| `GET /api/robot/motors` | motors array only |
| `GET /api/robot/cameras` | cameras array only |
| `GET /api/robot/can` | CAN telemetry only |
| `GET /api/simulation/status` | MuJoCo engine state (409 outside `mujoco` mode) |
| `WS /ws/hardware` | connection snapshots every `HARDWARE_CHECK_INTERVAL` (3 s) |
| `WS /ws/telemetry` | telemetry frames every `1/MIRALITY_TELEMETRY_HZ` (default 10 Hz) |

Every telemetry frame carries `source`: `simulated`, `physical` or
`unavailable`; `measurement_state`; `measurement_error`;
`last_measured_at`; `captured_at`; and `stale_after_s`. A `null` field means
*not measured* — it is never represented as zero.

## Per-motor fields

`id`, `joint` (J1–J7, `J8 (gripper)`), `detected`, `responding`, `enabled`,
`position_rad` (measured feedback), `velocity_rad_s`, `acceleration_rad_s2`,
`torque_nm`, `control` (deprecated compatibility name),
`commanded_position_rad`, `position_error_rad`, `temperature_mos_c`,
`temperature_rotor_c`, `fault`, `last_feedback_at`, `source`.

`position_error_rad` is `commanded_position_rad - position_rad` and is emitted
only when both values genuinely exist. There is currently no safe controller
command source in hardware mode, so commanded positions and errors are `null`.

## Physical OpenArm state retrieval

The hardware provider owns one `ReadOnlyCanObserver`
(`app/hardware/physical_can.py`) for the configured SocketCAN interface. It
implements only the Damiao/OpenArm STATE request/response protocol for the
pedestal right arm:

- motors J1–J8 use send IDs `0x01`–`0x08` and response IDs `0x11`–`0x18`;
- a state request is sent on CAN ID `0x7FF` with payload
  `[motor_id_lo, motor_id_hi, 0xCC, 0, 0, 0, 0, 0]`;
- a state response has at least eight bytes and contains position, velocity,
  torque, MOS temperature, rotor temperature and the status/error nibble;
- acceleration is not present in this protocol and remains `null`.

The implementation and scaling were checked against upstream
`openarm_can` (`CanPacketEncoder::create_refresh_command` and
`CanPacketDecoder::parse_motor_state_data`) and the pedestal motor types in
`openarm_driver`: `DM8009, DM8009, DM4340, DM4340, DM4310×4`.

The observer does **not** use the high-level `openarm_can` initialization or
`openarm_driver`. Those APIs mix useful reads with control-oriented writes;
in particular the gripper initialization writes a control-mode parameter.
Mirality therefore decodes STATE frames directly.

### Safe and unsafe operations

Safe for this milestone:

- opening a SocketCAN RAW socket;
- receiving State frames, including passive traffic already on the bus;
- low-rate STATE refresh requests (`0xCC`), as used by upstream health/read
  examples;
- `ip -details -json link show` for interface state;
- the existing one-shot `openarm-can-cli show_param` diagnostic fallback,
  which reads registers and is never used as the telemetry path.

Forbidden and not used:

- `openarm-can-cli monitor`, `enable`, `set_zero`, `write_param`,
  `clear_error`, `change_id`, `change_baud`, `discover` or `can_configure`;
- `openarm-can-cli diagnose` for routine monitoring;
- `OpenArm.enable_all()`, `disable_all()`, `set_zero_all()`, MIT/position/velocity
  control, parameter writes, calibration or zeroing;
- starting a Dora control dataflow merely to obtain telemetry.

### CAN-FD ownership and refresh policy

There is one backend-owned observer socket per hardware provider. Provider
access is serialized, so the 10 Hz publisher and diagnostics do not open
independent CAN readers. SocketCAN also permits passive reception of traffic
generated by an already-running controller.

`MIRALITY_PHYSICAL_CAN_REFRESH=true` (default) sends one conservative refresh
burst for the eight expected motors at the telemetry rate, with a minimum
interval floor. This is read-only but is still bus traffic. If an external
controller owns the robot, set:

```bash
MIRALITY_PHYSICAL_CAN_REFRESH=false
```

to make Mirality a passive listener. Passive mode also suppresses the one-shot
`show_param` fallback, so Mirality does not add a second active CAN reader while
another controller owns the bus. Mirality does not invent state: without visible
STATE traffic, measurements stay `null` and telemetry is unavailable/connecting.

`MIRALITY_PHYSICAL_CAN_STALE_AFTER` controls the staleness window (default
`1.0` s). Stale frames retain the last measured values and their original
`last_feedback_at`; `responding` becomes false and the frame-level measurement
state becomes `stale`.

## What is available per provider

| Field | `simulation` (mock) | `mujoco` | `hardware` |
|---|---|---|---|
| position / velocity | sine-wave synthetic | real `qpos`/`qvel` | STATE feedback, or `null` before/without response |
| acceleration | null | real `qacc` | null — not in the protocol |
| torque | synthetic | `qfrc_actuator` | STATE feedback, or `null` |
| commanded target | null | ramped ctrl value | null — no controller command source |
| temperature | synthetic | **null** (not simulated) | MOS/rotor STATE feedback, or `null` |
| enabled | `false` (disarmed) | true while stepping | status nibble `0x1`, or `null` before feedback |
| gripper position | synthetic | finger joint | J8 STATE feedback, or `null` |
| gripper open fraction | derived | derived | null unless a verified conversion is added |
| EE position / contacts / sim time | null | real | null |
| CAN state/bitrate | synthetic | n/a (skipped) | `ip -details` sysfs + observer diagnostics |
| KER stream | synthetic | n/a | independent KER subsystem/probe |
| camera presence | synthetic | unknown | `/dev/...` node presence only |

## Frontend visualization contract

The reusable `OpenArmViewport` loads `/models/openarm_v20_mirality.urdf` and
the existing OpenArm v2.0 DAE assets. It maps telemetry array indices to URDF
joints as follows:

| Telemetry | URDF joint |
|---|---|
| J1–J7 | `openarm_right_joint1`–`openarm_right_joint7` |
| J8 | `openarm_right_finger_joint1` (`finger_joint2` mimics it) |

Joint updates are applied imperatively from the telemetry store; they do not
re-render React at 10 Hz. `null` positions are skipped. If no value has ever
arrived the model stays in its neutral URDF pose; if values become stale or
the robot disconnects, the last valid pose is retained and an overlay labels
the state. The viewport is explicitly labelled as a 3D model, not camera
imagery.

Simulation mode accepts only `source=simulated` telemetry. Hardware mode
accepts only `source=physical` telemetry. KER leader encoder values are never
used as follower joint positions.

## KER telemetry

`present` (USB 303a:4002 or sysfs entry), `streaming` (real encoder frames),
`rate_hz`, `channels`, `last_data_at`. The KER is a *leader*: its state never
contributes to follower robot connection or follower joint measurements. The
Control Robot page does not start KER streaming.

## Camera telemetry

`present` means only that the configured `/dev/camera_wrist_right` or
`/dev/camera_wrist_left` node exists. Frame capture and video streaming are not
implemented; `streaming`, `fps` and `last_frame_at` remain `null` on current
providers. The UI therefore distinguishes “detected” from “video unavailable”.

## Rates

- Connection checks: `HARDWARE_CHECK_INTERVAL` (3 s), probes rate-limited by
  `HARDWARE_PROBE_INTERVAL` (60 s) or `POST /api/hardware/refresh`.
- Telemetry frames: `MIRALITY_TELEMETRY_HZ` (10 Hz default, 1–60 Hz). The
  physical observer blocks only for a small response window and is serialized
  through one provider lock.
- STATE refresh traffic: at most one burst per motor per
  `min_refresh_interval_s` in the observer; currently conservative relative
  to CAN-FD capacity and far below control-loop rates.

## Verification status

Automated tests use fake SocketCAN sockets, fake sysfs trees and canned command
output. They verify frame encoding/decoding, null-versus-zero handling,
staleness, error propagation, provider behavior, API/WebSocket publishing and
frontend source separation.

No physical OpenArm, CAN adapter, KER or camera was connected during this
implementation. Real hardware verification remains outstanding; in particular,
the exact gripper motor-angle-to-URDF finger relationship must be validated on
hardware before interpreting J8 as a gripper percentage.
