/**
 * Client for the Mirality Core backend (FastAPI, see backend/README.md).
 * All backend communication goes through this module.
 */

export const API_BASE_URL = (
  process.env.NEXT_PUBLIC_MIRALITY_API_URL ?? "http://127.0.0.1:8765"
).replace(/\/+$/, "");

export type Mode = "simulation" | "hardware" | "mujoco";

export type ConnectionState =
  | "connected"
  | "partial"
  | "disconnected"
  | "connecting"
  | "unknown";

export type CheckStatus = "pass" | "fail" | "unknown" | "skipped" | "pending";

export type OperationalState =
  | "idle"
  | "initializing"
  | "ready"
  | "operating"
  | "paused"
  | "fault"
  | "emergency_stopped"
  | "unknown";

export type CalibrationState =
  | "calibrated"
  | "uncalibrated"
  | "calibrating"
  | "calibration_required"
  | "unknown";

export type TelemetrySource = "simulated" | "physical" | "unavailable";

export type HealthResponse = {
  status: string;
  service: string;
  version: string;
  mode: Mode;
  simulated: boolean;
  uptime_s: number;
  time: string;
};

export type HardwareStatus = {
  mode: Mode;
  simulated: boolean;
  provider: string;
  robot: {
    name: string;
    type: string;
    connection: ConnectionState;
    can_interface: string;
    motors: {
      expected: number;
      detected: number;
      responding_count: number;
      responding: boolean | null;
      missing_ids: number[];
    };
    calibrated: boolean | null;
    enabled: boolean | null;
    operational: OperationalState;
    calibration_state: CalibrationState;
  };
  leader: { type: string; connected: boolean | null; streaming: boolean | null };
  cameras: { right: boolean | null; left: boolean | null };
  cycle: number;
  updated_at: string | null;
};

export type CheckReport = {
  id: string;
  label: string;
  status: CheckStatus;
  message: string;
  error: string | null;
  hint: string | null;
  simulated: boolean;
  checked_at: string | null;
  last_success_at: string | null;
  duration_ms: number | null;
  details: Record<string, unknown>;
};

export type MotorState = {
  id: number;
  joint: string;
  detected: boolean;
  responding: boolean;
  enabled: boolean | null;
  position_rad: number | null;
  velocity_rad_s: number | null;
  acceleration_rad_s2: number | null;
  torque_nm: number | null;
  control: number | null;
  temperature_mos_c: number | null;
  temperature_rotor_c: number | null;
  fault: string | null;
  last_feedback_at: string | null;
  source: TelemetrySource;
};

export type HardwareDiagnostics = {
  mode: Mode;
  simulated: boolean;
  provider: string;
  robot_connection: ConnectionState;
  checks: CheckReport[];
  motors: MotorState[];
  tools: Record<string, boolean>;
  cycle: number;
  updated_at: string | null;
};

export type HardwareConfig = {
  mode: Mode;
  simulated: boolean;
  provider: string;
  robot_name: string;
  robot_type: string;
  leader_type: string;
  can_interface: string;
  expected_motor_ids: number[];
  check_interval_s: number;
  probe_interval_s: number;
  active_probes: boolean;
  camera_devices: Record<string, string>;
  sim_scenario: string | null;
  telemetry_hz: number;
};

export type HardwareSnapshotMessage = {
  type: "hardware_snapshot";
  status: HardwareStatus;
  diagnostics: HardwareDiagnostics;
};

// -- telemetry -------------------------------------------------------------

export type MotorTelemetry = MotorState;

export type CanTelemetry = {
  interface: string;
  exists: boolean | null;
  up: boolean | null;
  state: string | null;
  fd: boolean | null;
  bitrate: number | null;
  data_bitrate: number | null;
  restart_ms: number | null;
  last_success_at: string | null;
  error: string | null;
  source: TelemetrySource;
};

export type CameraTelemetry = {
  side: string;
  device: string | null;
  present: boolean | null;
  streaming: boolean | null;
  fps: number | null;
  last_frame_at: string | null;
  error: string | null;
  source: TelemetrySource;
};

export type LeaderTelemetry = {
  type: string;
  present: boolean | null;
  streaming: boolean | null;
  rate_hz: number | null;
  channels: number | null;
  last_data_at: string | null;
  error: string | null;
  source: TelemetrySource;
};

export type RobotTelemetry = {
  mode: Mode;
  simulated: boolean;
  provider: string;
  source: TelemetrySource;
  captured_at: string;
  connection: ConnectionState;
  operational: OperationalState;
  calibration_state: CalibrationState;
  motors: MotorTelemetry[];
  can: CanTelemetry;
  leader: LeaderTelemetry;
  cameras: CameraTelemetry[];
  gripper: { position_rad: number | null; open_fraction: number | null } | null;
  ee_position: number[] | null;
  sim_time_s: number | null;
  contacts: number | null;
};

export type RobotTelemetryMessage = {
  type: "robot_telemetry";
  telemetry: RobotTelemetry;
};

export type RobotStateResponse = {
  mode: Mode;
  simulated: boolean;
  provider: string;
  source: TelemetrySource;
  connection: ConnectionState;
  operational: OperationalState;
  calibration_state: CalibrationState;
  enabled: boolean | null;
  motors_responding: number;
  motors_expected: number;
  leader_streaming: boolean | null;
  cameras: Record<string, boolean | null>;
  can_up: boolean | null;
  updated_at: string | null;
};

// -- simulation ------------------------------------------------------------

export type SimEngineState = "stopped" | "initializing" | "running" | "paused" | "fault";

export type JointLimit = { joint: string; min: number; max: number };

export type SimulationStatus = {
  active: boolean;
  state: SimEngineState;
  scene: string | null;
  model: string | null;
  arm: string | null;
  sim_time_s: number | null;
  physics_hz: number | null;
  realtime_rate: number | null;
  contacts: number | null;
  targets: number[] | null;
  limits: JointLimit[];
  actions: string[];
  error: string | null;
  simulated: boolean;
};

export type SimCommandResponse = {
  ok: boolean;
  message: string;
  status: SimulationStatus;
};

export type SimCommandAction = "start" | "pause" | "resume" | "reset" | "stop";

const REQUEST_TIMEOUT_MS = 5000;

async function request<T>(path: string, init?: RequestInit, timeoutMs = REQUEST_TIMEOUT_MS): Promise<T> {
  const response = await fetch(`${API_BASE_URL}${path}`, {
    ...init,
    cache: "no-store",
    signal: AbortSignal.timeout(timeoutMs),
  });
  if (!response.ok) {
    throw new Error(`Mirality Core responded with HTTP ${response.status} for ${path}`);
  }
  return (await response.json()) as T;
}

export const fetchHealth = () => request<HealthResponse>("/api/health");
export const fetchHardwareStatus = () => request<HardwareStatus>("/api/hardware/status");
export const fetchHardwareDiagnostics = () =>
  request<HardwareDiagnostics>("/api/hardware/diagnostics");
export const fetchHardwareConfig = () => request<HardwareConfig>("/api/hardware/config");

/** Re-runs every read-only connection check now. Never enables or moves the robot. */
export const refreshHardware = () =>
  request<HardwareDiagnostics>("/api/hardware/refresh", { method: "POST" }, 60000);

export function hardwareSocketUrl(): string {
  return `${API_BASE_URL.replace(/^http/, "ws")}/ws/hardware`;
}

export const fetchRobotState = () => request<RobotStateResponse>("/api/robot/state");
export const fetchRobotTelemetry = () => request<RobotTelemetry>("/api/robot/telemetry");
export const fetchSimulationStatus = () => request<SimulationStatus>("/api/simulation/status");

const post = <T>(path: string, body: unknown) =>
  request<T>(path, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(body),
  });

export const sendSimCommand = (action: SimCommandAction) =>
  post<SimCommandResponse>("/api/simulation/command", { action });
export const sendSimTargets = (targets: number[]) =>
  post<SimCommandResponse>("/api/simulation/targets", { targets });
export const sendSimGripper = (command: { position?: number; action?: "open" | "close" }) =>
  post<SimCommandResponse>("/api/simulation/gripper", command);
export const sendSimAction = (name: "lift" | "home") =>
  post<SimCommandResponse>("/api/simulation/action", { name });

export function telemetrySocketUrl(): string {
  return `${API_BASE_URL.replace(/^http/, "ws")}/ws/telemetry`;
}
