# OpenArm 2.0 — Compiled Technical Reference (for Mirality UI research)

## 1. Product Overview

- **OpenArm 2.0**: open-source 7-DOF humanoid arm for physical-AI research (data collection → training → reproducible evaluation).
- Human-scale proportions (~160–165 cm person), QDD backdrivable motors, high compliance, mechanical limits on every joint.
- Payload: **4.1 kg nominal** (held 1 min, worst posture) / **6.0 kg peak** (3 s move + 1 s hold). Payload includes the end-effector.
- Control bus: **CAN-FD**. Structure: aluminum + stainless steel, MISUMI-frame base, M6-tapped base plate.
- Ecosystem: **OpenArm 2.0** (arm), **OpenArm Cell** (standardized eval enclosure — NOT used by Mirality deployment), **OpenArm KER** (motorless leader arm — Mirality's leader).
- Repos: `github.com/enactic/openarm` (umbrella), plus dedicated repos per component (`openarm_can`, `openarm_ker`, `openarm_dataset`, `openarm_description`, `openarm_ros2`, `dora-openarm-*`).

### Joints & motors
- 8 joints per arm: J1–J7 (arm) + J8 (gripper).
- Motors (Damiao): J1–J2 = **DM-J8009P-2EC** (9:1 QDD, 20 Nm rated); J3–J4 = **DM-J4340** (40:1, *not* QDD, 9 Nm rated); J5–J7 + J8 = **DM-J4310-2EC V1.1** (10:1 QDD, 3 Nm rated). All 24 V, CAN interface, 14-bit magnetic encoders ×2.
- Gripper: compact parallel gripper, replaceable fingers, **in-hand Arducam B0495 camera** per arm (UVC, global shutter AR0234, 1920×1200 @50fps / 960×600 @80fps USB 3.0).
- Head stereo camera (ZED mini) is optional, required only for `ROBOT=cell` — **not used in Mirality deployment**.

### KER (leader device — Mirality's teleop input)
- Motorless leader, kinematics identical to OpenArm 2.0, links at 70% scale → 1:1 joint-angle mapping, no retargeting.
- 7+1 encoder modules (magnetic encoders + bearings + hw limits), daisy-chained IDs: right arm 1–8, left arm 9–16. J8 = trigger.
- USB-C connection, M5Stack display (`idVendor 303a`, appears as `303a:4002` in lsusb), firmware v1.0.0.
- **Not yet released** (design being finalized) per docs.
- Calibration: physical jig procedure (seat arms, fasten J8, "Zero Reset All" on display).
- `openarm-ker-cli ping` (device info) and `openarm-ker-cli stream` (encoder angles + stream rate; press green button on display to start streaming).
- Foot pedal (3-button, SANWA Supply recommended) controls recording states: right(c)=start/success, left(a)=fail (long press=cancel), middle(b)=quit (long press=start/pause arms).

## 2. Software Stack Layers

```
Mirality UI  →  agent service  →  ┌─ Dora dataflows (teleop, collection, inference)
                                  ├─ openarm-can-cli / openarm_can lib (SocketCAN)
                                  └─ lerobot-train, openarm-dataset-convert
                                       │
                              USB→CAN adapter (SocketCAN) → OpenArm arms
                              USB-C → KER, foot pedal, cameras
```

- **openarm_can**: C++ library over Linux SocketCAN, Python bindings available. Classes: `OpenArm` (orchestrator), `ArmComponent`, `GripperComponent` (`open()`, `close()`, `set_position()`). MIT control mode only: `MITParam{kp, kd, q, dq, tau}` — PD + feedforward torque; no inner position loop, no Ki/DOB built in.
- **Callback modes**: `STATE` (control responses), `PARAM` (param queries). `recv_all(timeout_us)` after commands (500 µs normal, 2000 µs for enable/param ops). >1000 Hz control loop on 8 motors = unstable CAN.
- **Dora nodes** (Python processes, Arrow arrays over Dora topics, wired by `dataflow.yaml`):
  - Control: `dora-openarm`, `dora-openarm-ker`, `dora-openarm-cell-lifter`, `dora-openarm-kinematics`
  - Collection: `dora-openarm-data-collection`, `dora-openarm-data-collection-ui` (web UI at `localhost:8000`), `dora-openarm-dataset-recorder`, `dora-opencv-image-splitter`
  - Bridging: `dora-openarm-mujoco` (sim)
  - Inference: `dora-openarm-observer`, `dora-openarm-inference-controller`, `dora-openarm-actions-executor` (Hermite upsample 30→250 Hz + biquad LPF 15 Hz), `dora-openarm-local-policy-server` ($SOCKET), `dora-openarm-docker-policy-server` ($IMAGE), `dora-openarm-quitter`
  - Mocks: `dora-openarm-dummy`, `-dummy-ker`, `-dummy-cell-lifter`, `-dummy-camera`, `-dummy-policy-server`
- **ROS2** (optional): `openarm_ros2` + `openarm_bringup`; `joint_trajectory_controller` / `forward_position_controller`; topics `/joint_states`, `/tf`, trajectory actions; `use_fake_hardware:=false` + CAN iface args for real hw; MoveIt2 integration unstable/in-dev; `arm_prefix` namespacing for multi-robot; goal tolerance NOT checked by default (trajectory "success" ≠ reached).
- **Description package**: URDF/xacro, `arm_type:=v2.0`, `robot_preset` (default_bimanual, right_arm, left_arm, ±pinch_gripper); joints `openarm_<side>_joint1..7` + `finger_joint1/2`; EE base link at J7 — fingertips 0.170 m below `ee_base_link` on −Z.

## 3. All Commands (verbatim)

### CAN interface & motor setup
```bash
# Install CAN utils
sudo apt install -y software-properties-common
sudo add-apt-repository -y ppa:openarm/main
sudo apt update
sudo apt install -y can-utils iproute2 libopenarm-can-dev openarm-can-utils

# Interface config (default: 1Mbps nominal / 5Mbps data, CAN-FD)
openarm-can-cli can_configure                      # all interfaces can0–can3
openarm-can-cli -i can0 can_configure
openarm-can-cli -i can0 can_configure --no-fd      # classic CAN 2.0
openarm-can-cli -i can0 can_configure -b 1000000 -d 5000000 --sp 0.75 --dsp 0.75 --dsjw 2 --rm 100
openarm-can-configure-socketcan-4-arms -fd -b 1000000 -d 5000000

# Manual (SocketCAN)
sudo ip link set can0 down
sudo ip link set can0 type can bitrate 1000000 dbitrate 5000000 fd on
sudo ip link set can0 up
ip link show | grep can

# Raw sanity test
candump can0
cansend can0 001#FFFFFFFFFFFFFFFC   # enable motor ID 1 (LED→green)
cansend can0 001#FFFFFFFFFFFFFFFD   # disable motor ID 1
```

### openarm-can-cli subcommands
```bash
openarm-can-cli -i can0 discover                  # scan motors; fast scan 1M/5M/8M/10M
openarm-can-cli -i can0 discover --full-scan      # all 12 baudrates (slow)
openarm-can-cli -i can0 discover -m 32            # max ID
# ⚠ MUST re-run can_configure after discover — interface lands on scanned baudrate

openarm-can-cli -i can0 show_param [--id 1,2,3]   # read all motor registers
openarm-can-cli -i can0 write_param -c <ID> -r <RID> -v <VAL> [--save]   # ⚠ flash ~10k limit
openarm-can-cli -i can0 enable [--id 1,2,3]       # torque on (default IDs 1-8)
openarm-can-cli -i can0 disable [--id 1,2,3]
openarm-can-cli -i can0 monitor [--id 1,2,3] [-t 100] [-d 6000]  # live pos/vel/torque/temp
openarm-can-cli -i can0 change_baud -b <BAUD> -c <ID> [--save]   # ⚠ match iface to CURRENT baud first, power-cycle after --save
openarm-can-cli -i can0 change_id -c <CUR> -s <NEW> [-m 17] [--save]  # ⚠ IDs must be unique per bus
openarm-can-cli -i can0 set_zero [--id 1,2]
openarm-can-cli -i can0 clear_error [--id 1,2]
```

Motor CAN IDs: sender `0x01`–`0x08` (J1–J8), receiver/master `0x11`–`0x18`. Baudrate codes: 0=125K … 4=1M, 9=5M, 10=8M, 11=10M.

### Calibration
```bash
# Zero-position (arm MOVES automatically — clear workspace, e-stop ready)
openarm-can-zero-position-calibration                        # v2.0, can0, right arm
openarm-can-zero-position-calibration --robot-version v1
openarm-can-zero-position-calibration --canport can1 --arm-side left_arm
openarm-can-calibration-in-cell --arm-side right_arm         # Cell only: raises lifter can2 first
# Leader and follower calibrated separately, independent state.
```

### Demo & firmware
```bash
openarm-can-demo     # init → query IDs → position/torque tests → gripper → monitor → disable
```
Motor ID config + firmware flash = **Windows-only Damiao Debugging Tool** (serial/UART 921600 bps). Firmware V3 files: `APP_DM4310(V3)_V5017_04.bin`, `APP_DM4340(V3)_V5117_04.bin`, `APP_DM8009(V3)_V6417_04.bin`. ⚠ Do not interrupt flashing.

### Data collection (Dora)
```bash
sudo apt install -y build-essential python3.12-dev   # Ubuntu 24.04
git clone --recurse-submodules https://github.com/enactic/dora-openarm-data-collection.git
cd dora-openarm-data-collection && uv sync --locked && source .venv/bin/activate
git submodule update --init --recursive   # if cloned without --recurse-submodules

LEADER=dummy ROBOT=dummy scripts/dora-envsubst run dataflow.yaml --uv   # smoke test
# LEADER: ker | vr | webxr | dummy     (Mirality: ker only)
# ROBOT:  cell | pedestal | mujoco | dummy   (Mirality: pedestal)
LEADER=ker ROBOT=pedestal scripts/dora-envsubst run dataflow.yaml --uv
# Web UI: http://localhost:8000 — Pause Arm / Start Arm buttons
# Data → data/$LEADER-$ROBOT/ (OpenArm Dataset format); metadata_$ROBOT.yaml = location/operator/tasks
# pedestal mode: action + state only, NO camera images
```

Camera setup (Arducam serials via ArducamUvcConfigUpdateTool): `CELL1_CAM_RIGHT`, `CELL1_CAM_LEFT`, `CELL1_CAM_CEILING`; ZED head `2b03:f682`. udev symlinks → `/dev/camera_wrist_right|left|ceiling|head_stereo`. *(Mirality: only the 2 in-gripper cams.)*

KER udev rule: `SUBSYSTEM=="usb", ATTRS{idVendor}=="303a", MODE="0666"`.

### Dataset & training
```bash
git clone https://github.com/enactic/openarm_dataset.git && cd openarm_dataset && uv sync
uv run openarm-dataset-convert <collected_path> <output_path> --format lerobot_v3.0   # or lerobot_v2.1

uv venv -p 3.12 && source .venv/bin/activate
uv pip install 'lerobot[training]'==0.6.1
lerobot-train \
  --dataset.repo_id=<hf-dataset> \
  --policy.type=act \
  --output_dir=outputs/train \
  --policy.device=cuda \
  --policy.repo_id=$HF_USER/<model> \
  --policy.push_to_hub True \
  --wandb.enable=false --num_workers=8 --steps=10000
```

### Inference (policy server contract)
- Transport: UNIX socket (`$SOCKET`), JSON lines. Observation = Arrow IPC file (`/dev/shm/obs_*.arrow`) + JSON metadata (camera dims). `reset:true` on first tick of episode.
- Input: 16-DOF positions `[right_arm 7 | right_gripper 1 | left_arm 7 | left_gripper 1]` + 5 camera frames (600×960 RGB).
- Output JSON: `{ "interval": 33333333, "cutoff_hz": 15, "positions": [[16 floats], ...] }` (30 Hz; empty `positions:[]` skips tick).
- Example: `dora-openarm-evaluation` repo; local server `python src/local_policy_server.py /dev/shm/policy-server.socket` + `SOCKET=/dev/shm/policy-server.socket dora run dataflow-local-inference.yaml --uv`; or Docker image + `dora run dataflow-docker-inference.yaml`.

## 4. Safety & Operational Constraints (encode in UI)

- Arm moves automatically during calibration/demo → mandatory pre-run warning (clear workspace, e-stop in reach, PPE).
- High backdrivability → **loads drop fast on power loss/e-stop**.
- Flash writes (motor params, baud, IDs) ≈ **10,000-cycle limit** — never loop, always confirm.
- After `discover` → always re-run `can_configure`.
- `change_baud`/`change_id`: match interface to motor's *current* baud first; power-cycle after `--save`; IDs unique per bus.
- >1000 Hz control cycle (8 motors) → unstable CAN.
- Gain tuning order: Kp → Kd → gravity comp → friction comp → Ki/DOB (last resort, don't combine Ki+DOB). High gain + distant target = dangerous velocity.
- FAQ fixes: CAN bus-off → `ip link down/up`; J4→J8 wiring wears first; camera dropouts → USB hub aux power / direct-PC connect; cell area-sensor Reach-In Stop.

## 5. Mirality Deployment Facts (confirmed)

- Single operator PC: **Windows + WSL Ubuntu 22.04**, `localhost` only, packaged as `.exe` + CMD launcher.
- `LEADER=ker`, `ROBOT=pedestal` — no Cell, no leader selection.
- Cameras = 2× in-gripper Arducam B0495 only.
- Backend = a service we build (executes the commands above; UI can't shell out).
- **UNVERIFIED RISK**: SocketCAN inside WSL2 — needs kernel CAN modules + `usbipd-win` USB passthrough. Validate: `usbipd bind/attach` → `modprobe can can_raw` → `ip link show` → `openarm-can-cli discover`.

## 6. Appendix — verified 2026-12-15 (Mirality Core v0.2 work)

- **`openarm-mujoco`** is a real PyPI package (`openarm_mujoco.v2`, v3.1.0 on
  mujoco 4.1.0): `openarm_pedestal_xml()` / `openarm_cell_xml()` /
  `openarm_demo_xml()` return scene paths; `JointResolver(model)` maps
  `[J1..J7, finger]` driver arrays into `ctrl`/`qpos`.
- **Pedestal scene**: bimanual torso, 18 joints (2 arms × 7 + 2 finger pairs),
  16 position actuators (ctrlrange = joint range, e.g. right J1 [-1.396, 3.491]),
  `home` keyframe (J4 = π/2), timestep 1 ms, ~9,700 steps/s on a laptop CPU.
- **Gripper**: right `finger_joint1` range [-0.785, 0]; **-0.785 = open**,
  **0 = closed** (measured fingertip distance 0.131 m vs 0.019 m).
  `finger_joint2` is unactuated, mimics joint1 via an equality constraint.
- Sites: `arm_origin`, `left/right_ee_control_point`. Cameras in scene:
  `camera_wrist_left/right`, `camera_head_left/right`.
- **`dora-openarm-mujoco`** node accepts 8-float position arrays per arm and
  drives either `qpos` (kinematic, default) or `ctrl` (dynamic, `--ctrl`).
- ⚠ Confirmed in upstream source (`openarm_can`, `monitor_motor_status_commands.cpp`,
  `diagnose_commands.cpp`): `openarm-can-cli monitor` and `diagnose` call
  `enable_all()` (torque ON) before sampling — unsafe for status checks.
