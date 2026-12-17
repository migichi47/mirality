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

export type MeasurementState =
  | "not_checked"
  | "connecting"
  | "available"
  | "stale"
  | "unavailable"
  | "error";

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
  commanded_position_rad: number | null;
  position_error_rad: number | null;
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
  id: string | null;
  name: string | null;
  role: string | null;
  device: string | null;
  stable_id: string | null;
  present: boolean | null;
  streaming: boolean | null;
  fps: number | null;
  width: number | null;
  height: number | null;
  frame_count: number | null;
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
  measurement_state: MeasurementState;
  measurement_error: string | null;
  last_measured_at: string | null;
  stale_after_s: number;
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
  measurement_state: MeasurementState;
  measurement_error: string | null;
  last_measured_at: string | null;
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

// -- KER leader device -------------------------------------------------------

export type KerPhase =
  | "not_checked"
  | "not_detected"
  | "usb_detected"
  | "permission_denied"
  | "dependencies_missing"
  | "connected"
  | "streaming"
  | "stream_idle"
  | "stopped"
  | "lost"
  | "error";

export type KerStreamState = "stopped" | "starting" | "running" | "stopping" | "failed";

export type KerUsbDevice = {
  usb_id: string;
  name: string | null;
  sysfs_name: string | null;
  busnum: number | null;
  devnum: number | null;
  dev_node: string | null;
  readable: boolean | null;
  writable: boolean | null;
  accessible: boolean | null;
};

export type KerUsbStatus = {
  checked: boolean;
  checked_at: string | null;
  platform_linux: boolean | null;
  usb_bus_visible: boolean | null;
  lsusb_available: boolean;
  lsusb_saw_device: boolean | null;
  device: KerUsbDevice | null;
  other_m5stack_id: string | null;
  attached_usb_ids: string[];
  hint: string | null;
};

export type KerPingResult = {
  attempted: boolean;
  ok: boolean | null;
  checked_at: string | null;
  duration_ms: number | null;
  exit_code: number | null;
  timed_out: boolean;
  usb_id: string | null;
  firmware: string | null;
  hardware: string | null;
  updated: string | null;
  packet_size_bytes: number | null;
  fields: Record<string, unknown>[];
  firmware_matches: boolean | null;
  error: string | null;
};

/** Leader-side KER encoder channel — NOT a follower robot joint position. */
export type KerChannelState = {
  id: number;
  arm: "right" | "left";
  joint: string;
  angle_deg: number | null;
};

export type KerFrame = {
  captured_at: string;
  rate_hz: number;
  received: number;
  lost: number;
  checksum_errors: number;
  channels: KerChannelState[];
  raw: string | null;
};

export type KerStreamStatus = {
  state: KerStreamState;
  pid: number | null;
  started_at: string | null;
  ended_at: string | null;
  exit_code: number | null;
  stop_requested: boolean;
  frames_received: number;
  rate_hz: number | null;
  last_frame_at: string | null;
  stale: boolean;
  error: string | null;
  stderr_tail: string[];
};

export type KerStatus = {
  device: string;
  leader: string;
  phase: KerPhase;
  usb: KerUsbStatus;
  ping: KerPingResult;
  stream: KerStreamStatus;
  telemetry: KerFrame | null;
  updated_at: string;
  hint: string | null;
};

export type KerDiagnostics = {
  generated_at: string;
  platform_linux: boolean;
  usb: KerUsbStatus;
  checks: CheckReport[];
  windows_usb_state: string;
  setup_notes: string[];
};

export type KerSnapshotMessage = {
  type: "ker_snapshot";
  status: KerStatus;
};

export const fetchKerStatus = () => request<KerStatus>("/api/ker/status");
export const fetchKerDiagnostics = () => request<KerDiagnostics>("/api/ker/diagnostics");

/** Re-runs USB detection (sysfs + lsusb). Read-only. */
export const kerDetect = () => request<KerStatus>("/api/ker/detect", { method: "POST" });
/** Runs `openarm-ker-cli ping`. Read-only; never enables anything. */
export const kerPing = () => request<KerPingResult>("/api/ker/ping", { method: "POST" }, 15000);
export const kerStreamStart = () =>
  request<KerStreamStatus>("/api/ker/stream/start", { method: "POST" });
export const kerStreamStop = () =>
  request<KerStreamStatus>("/api/ker/stream/stop", { method: "POST" });

export function kerSocketUrl(): string {
  return `${API_BASE_URL.replace(/^http/, "ws")}/ws/ker`;
}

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

// -- leaders ---------------------------------------------------------------

export type LeaderKind = "ker";

export type LeaderInfo = {
  id: string;
  kind: LeaderKind;
  label: string;
  connection: ConnectionState;
  paired: boolean;
  authorized: boolean;
  streaming: boolean;
  target: string | null;
  owns_target: boolean;
  paired_at: string | null;
  last_seen_at: string | null;
  session_expires_at: string | null;
  revoked: boolean;
  details: Record<string, unknown>;
};

// -- centralized devices / cameras -----------------------------------------

export type DeviceReadinessState =
  | "not_checked"
  | "not_detected"
  | "connecting"
  | "connected"
  | "ready"
  | "stale"
  | "unavailable"
  | "error";

export type OverallReadinessState =
  | "not_configured"
  | "not_ready"
  | "partially_ready"
  | "ready";

export type DeviceCategory = {
  id: string;
  label: string;
  required: boolean;
  state: DeviceReadinessState;
  message: string;
  hint: string | null;
  checks: CheckReport[];
};

export type CameraConnectionState =
  | "missing"
  | "detected"
  | "connecting"
  | "streaming"
  | "stale"
  | "error"
  | "unavailable";

export type CameraDevice = {
  id: string;
  name: string;
  role: string;
  device_path: string | null;
  stable_id: string | null;
  configured: boolean;
  required: boolean;
  present: boolean;
  state: CameraConnectionState;
  streaming: boolean;
  fps: number | null;
  width: number | null;
  height: number | null;
  frame_count: number;
  last_frame_at: string | null;
  error: string | null;
  preview_url: string | null;
};

export type CameraSnapshot = {
  backend_available: boolean;
  backend_error: string | null;
  updated_at: string;
  cameras: CameraDevice[];
};

export type DeviceReadiness = {
  mode: Mode;
  simulated: boolean;
  provider: string;
  updated_at: string;
  overall_state: OverallReadinessState;
  physical_observation: DeviceReadinessState;
  teleoperation: DeviceReadinessState;
  recording: DeviceReadinessState;
  ker: DeviceCategory;
  can: DeviceCategory;
  follower: DeviceCategory;
  cameras: DeviceCategory;
  controller: DeviceCategory;
  camera_devices: CameraDevice[];
  robot_connection: ConnectionState;
};

export type DeviceReadinessMessage = {
  type: "device_readiness";
  readiness: DeviceReadiness;
};

// -- runtime operating mode / teleoperation ---------------------------------

export type OperatingMode = "mujoco" | "hardware";
export type TeleoperationState =
  | "not_configured"
  | "unavailable"
  | "ready"
  | "starting"
  | "active"
  | "stopping"
  | "error";

export type TeleoperationStatus = {
  state: TeleoperationState;
  available: boolean;
  reason: string;
  active_session_id: string | null;
  started_at: string | null;
  leader_last_data_at: string | null;
  follower_last_measured_at: string | null;
  controller_health: string | null;
  faults: string[];
};

export type OperatingModeStatus = {
  active_mode: Mode;
  startup_mode: Mode;
  provider: string;
  simulated: boolean;
  switching: boolean;
  can_control_physical: boolean;
  teleoperation: TeleoperationStatus;
  last_switch_at: string | null;
  error: string | null;
};

export type OperatingModeResponse = {
  ok: boolean;
  message: string;
  status: OperatingModeStatus;
};

export type TeleoperationActionResponse = {
  ok: boolean;
  message: string;
  status: TeleoperationStatus;
};

// -- LeRobot recording -------------------------------------------------------

export type RecordingSessionState =
  | "configured"
  | "validating"
  | "ready"
  | "recording"
  | "stopping"
  | "completed"
  | "failed";

export type RecordingDevice = {
  id: string;
  label: string;
  source: TelemetrySource;
  provider: string;
  available: boolean;
  message: string;
};

export type RecordingDevicesResponse = {
  robots: RecordingDevice[];
  cameras: CameraDevice[];
  recording_backend_available: boolean;
  recording_backend_error: string | null;
  dataset_root: string;
  default_fps: number;
};

export type RecordingSession = {
  id: string;
  name: string;
  task: string;
  device_id: string;
  device_label: string;
  camera_ids: string[];
  dataset_name: string;
  dataset_path: string;
  fps: number;
  state: RecordingSessionState;
  episode_index: number | null;
  created_at: string;
  validated_at: string | null;
  started_at: string | null;
  stopped_at: string | null;
  duration_s: number;
  frames_written: number;
  camera_frames_written: Record<string, number>;
  fresh_camera_frames: Record<string, number>;
  reused_camera_frames: Record<string, number>;
  reused_robot_samples: number;
  warnings: string[];
  error: string | null;
};

export type RecordingValidation = {
  session_id: string;
  ready: boolean;
  checked_at: string;
  checks: CheckReport[];
  warnings: string[];
};

export type RecordingRootStatus = {
  root: string;
  configured_root: string;
  saved_root: string | null;
  environment_root: string | null;
  source: "default" | "saved" | "environment" | "session";
  writable: boolean;
  free_bytes: number | null;
  persisted: boolean;
};

export type RecordingDirectoryEntry = {
  name: string;
  path: string;
  writable: boolean;
};

export type RecordingDirectoryListing = {
  path: string;
  parent: string | null;
  exists: boolean;
  writable: boolean;
  free_bytes: number | null;
  entries: RecordingDirectoryEntry[];
  shortcuts: RecordingDirectoryEntry[];
};

export type DatasetHistoryEntry = {
  dataset_name: string;
  dataset_path: string;
  codebase_version: string | null;
  total_episodes: number;
  total_frames: number;
  total_videos: number;
  fps: number | null;
  last_recorded_at: string | null;
  status: string;
};

const REQUEST_TIMEOUT_MS = 5000;

async function request<T>(path: string, init?: RequestInit, timeoutMs = REQUEST_TIMEOUT_MS): Promise<T> {
  const response = await fetch(`${API_BASE_URL}${path}`, {
    ...init,
    cache: "no-store",
    signal: AbortSignal.timeout(timeoutMs),
  });
  if (!response.ok) {
    let detail: string | null = null;
    try {
      const body = (await response.json()) as { detail?: unknown };
      detail = typeof body.detail === "string" ? body.detail : null;
    } catch {
      // not a JSON error body
    }
    throw new Error(
      detail ?? `Mirality Core responded with HTTP ${response.status} for ${path}`,
    );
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
export const fetchRobotStatus = () => request<RobotStateResponse>("/api/robot/status");
export const fetchRobotTelemetry = () => request<RobotTelemetry>("/api/robot/telemetry");
export const fetchRobotDiagnostics = () => request<HardwareDiagnostics>("/api/robot/diagnostics");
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

// -- leaders ---------------------------------------------------------------

export const fetchLeaders = () => request<{ leaders: LeaderInfo[] }>("/api/leaders");

export const fetchDeviceReadiness = () => request<DeviceReadiness>("/api/devices/readiness");
export const refreshDeviceReadiness = () =>
  request<DeviceReadiness>("/api/devices/refresh", { method: "POST" }, 30000);
export const fetchCameraSnapshot = () => request<CameraSnapshot>("/api/cameras");
export const refreshCameraSnapshot = () =>
  request<CameraSnapshot>("/api/cameras/refresh", { method: "POST" }, 15000);
export const fetchOperatingMode = () => request<OperatingModeStatus>("/api/control/mode");
export const switchOperatingMode = (mode: OperatingMode) =>
  post<OperatingModeResponse>("/api/control/mode", { mode });
export const fetchTeleoperationStatus = () =>
  request<TeleoperationStatus>("/api/control/teleoperation");
export const requestTeleoperationStart = () =>
  request<TeleoperationActionResponse>("/api/control/teleoperation/start", { method: "POST" });
export const requestTeleoperationStop = () =>
  request<TeleoperationActionResponse>("/api/control/teleoperation/stop", { method: "POST" });

export type RecordingCreateRequest = {
  name: string;
  task: string;
  device_id: string;
  camera_ids: string[];
  dataset_name: string;
  fps?: number;
};

export const fetchRecordingDevices = () =>
  request<RecordingDevicesResponse>("/api/recording/devices");
export const fetchRecordingRoot = () =>
  request<RecordingRootStatus>("/api/recording/root");
export const updateRecordingRoot = (path: string, persist: boolean) =>
  post<RecordingRootStatus>("/api/recording/root", { path, persist });
export const browseRecordingDirectories = (path?: string) =>
  request<RecordingDirectoryListing>(
    `/api/recording/browse${path ? `?path=${encodeURIComponent(path)}` : ""}`,
  );
export const createRecordingDirectory = (path: string, name: string) =>
  post<RecordingDirectoryListing>("/api/recording/browse", { path, name });
export const fetchRecordingSessions = () =>
  request<{ sessions: RecordingSession[] }>("/api/recording/sessions");
export const createRecordingSession = (body: RecordingCreateRequest) =>
  post<RecordingSession>("/api/recording/sessions", body);
export const fetchRecordingSession = (sessionId: string) =>
  request<RecordingSession>(`/api/recording/sessions/${sessionId}`);
export const validateRecordingSession = (sessionId: string) =>
  request<RecordingValidation>(`/api/recording/sessions/${sessionId}/validate`, { method: "POST" }, 30000);
export const startRecordingSession = (sessionId: string) =>
  request<RecordingSession>(`/api/recording/sessions/${sessionId}/start`, { method: "POST" }, 30000);
export const stopRecordingSession = (sessionId: string) =>
  request<RecordingSession>(`/api/recording/sessions/${sessionId}/stop`, { method: "POST" }, 30000);
export const fetchRecordingHistory = () =>
  request<{ datasets: DatasetHistoryEntry[] }>("/api/recording/history");

export function deviceSocketUrl(): string {
  return `${API_BASE_URL.replace(/^http/, "ws")}/ws/devices`;
}

export function cameraSocketUrl(): string {
  return `${API_BASE_URL.replace(/^http/, "ws")}/ws/cameras`;
}

export function cameraPreviewUrl(cameraId: string): string {
  return `${API_BASE_URL}/api/cameras/${encodeURIComponent(cameraId)}/preview.mjpeg`;
}

export function telemetrySocketUrl(): string {
  return `${API_BASE_URL.replace(/^http/, "ws")}/ws/telemetry`;
}
