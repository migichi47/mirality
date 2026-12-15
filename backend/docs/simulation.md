# MuJoCo simulation

Mirality can run a **virtual OpenArm 2.0** with real physics — no hardware
needed, no fake animation. Commands change joint targets; the model's
position actuators track them under gravity, inertia and joint limits.

## What it uses

- [`mujoco`](https://pypi.org/project/mujoco/) ≥ 3.6 — physics engine.
- [`openarm-mujoco`](https://pypi.org/project/openarm-mujoco/) ≥ 2.3 — the
  official OpenArm MuJoCo package (`openarm_mujoco.v2`), published by Enactic.
  Scene: **`openarm_pedestal`** — bimanual torso on a pedestal, 18 joints,
  16 position actuators, `home` keyframe, 1 ms physics timestep.
- The same model family used by the upstream `dora-openarm-mujoco` Dora node
  (inspected; not run — Mirality embeds the model directly instead of running
  a Dora dataflow).

Mirality controls the **right arm** (motor IDs 1–8, J1–J7 + J8 gripper =
`finger_joint1`); the left arm is held at its home pose. `finger_joint2`
mimics `finger_joint1` through a model equality constraint.

## How to start it

```powershell
cd C:\Users\Elitebook\HyperDesktop\CODES\mirality\backend
wsl -d Ubuntu-22.04 -- bash -lc "MIRALITY_MODE=mujoco ./run.sh serve"
```

Then open **Simulation** in the dashboard sidebar
(<http://localhost:3000/simulation>). The 3D viewport loads the real OpenArm
v2.0 URDF (`public/models/`, built from `enactic/openarm_description`) and is
driven by `/ws/telemetry` at 10 Hz.

## Architecture

```
Browser ── POST /api/simulation/* ──► MujocoSimulationProvider ──► MujocoEngine
        ◄── WS /ws/telemetry ──────── TelemetryService ◄── engine.snapshot()
                                          ▲  mj_step() worker thread (~realtime)
```

- `MujocoEngine` (`app/simulation/engine.py`) loads the MJCF lazily on first
  use, steps physics in a daemon thread, and rate-limits targets
  (`MIRALITY_SIM_MAX_JOINT_SPEED`, default 1 rad/s) so motions ramp instead of
  snapping.
- `MujocoSimulationProvider` implements both the observation interface
  (`HardwareProvider`, `requires_can_bus=False`) and `SimulationCapable`, the
  only interface through which simulation commands exist.
- In `simulation` (mock) or `hardware` mode every `/api/simulation/*` endpoint
  answers **409** — that is the isolation boundary. The sim engine has no code
  path to SocketCAN, USB or the OpenArm CLI tools.

## Controls

| Endpoint | Effect |
|---|---|
| `POST /api/simulation/command` `{action}` | `start`, `pause`, `resume`, `reset`, `stop` (stop = freeze arm in place) |
| `POST /api/simulation/targets` `{targets:[8]}` | joint position targets J1–J8 in rad; rejected (422) outside model limits or non-finite |
| `POST /api/simulation/gripper` `{action:open|close}` or `{position}` | J8 target; −0.785 = open, 0 = closed |
| `POST /api/simulation/action` `{name}` | `lift` (raises the EE ~0.18 m) or `home` |
| `GET /api/simulation/status` | engine state, sim time, targets, joint limits, contacts |

Predefined poses live in `app/simulation/engine.py` (`HOME_POSE`, `LIFT_POSE`)
and were verified against the model (EE height via the
`right_ee_control_point` site).

## Simulation telemetry

Exposed through `/ws/telemetry` and `/api/robot/telemetry` at
`MIRALITY_TELEMETRY_HZ` (default 10 Hz): J1–J8 `qpos`, `qvel`, `qacc`,
actuator force (`qfrc_actuator`), current ctrl target, contact count
(`data.ncon`), sim time, EE world position, gripper open fraction.
Temperatures are **null** — the model does not simulate them.

## Simulated robot state

- `connection` = connected while the engine runs (derived from engine state,
  not from CAN checks — CAN checks report *skipped, not applicable*).
- `operational` = `initializing` / `ready` / `operating` (targets not yet
  reached) / `paused` / `fault`.
- `calibration_state` = `calibrated` (the model's joint zeros are exact).
- `enabled` = true while physics runs or is paused.

## Limitations

- **Cameras:** the MJCF scene contains `camera_wrist_left/right` (and two head
  cameras), but no frame capture is wired into Mirality yet — camera checks
  report *unknown*.
- **Contacts/collisions** are whatever the scene defines (upstream nodes
  disable self-collision by default; `ncon` is reported as-is).
- **No object interaction** is scripted — the scene's objects exist in the
  model but no manipulation workflow is built.
- **Left arm** is held at home; only the right arm is commandable, matching
  the single-arm `can0` deployment.
- The engine is a **thread inside the backend process**, not a Dora node:
  simpler and sufficient for v0.2, but the simulation cannot be shared with a
  Dora dataflow. If real teleop via Dora becomes needed, run
  `dora-openarm-mujoco` inside a dataflow instead and point Mirality at it —
  the provider interface already isolates that decision.
