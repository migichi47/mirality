/**
 * Client for the Mirality Core backend (FastAPI, see backend/README.md).
 * All backend communication goes through this module.
 */

export const API_BASE_URL = (
  process.env.NEXT_PUBLIC_MIRALITY_API_URL ?? "http://127.0.0.1:8765"
).replace(/\/+$/, "");

export type Mode = "simulation" | "hardware";

export type ConnectionState =
  | "connected"
  | "partial"
  | "disconnected"
  | "connecting"
  | "unknown";

export type CheckStatus = "pass" | "fail" | "unknown" | "skipped" | "pending";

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
  position_rad: number | null;
  velocity_rad_s: number | null;
  torque_nm: number | null;
  temperature_mos_c: number | null;
  temperature_rotor_c: number | null;
  fault: string | null;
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
};

export type HardwareSnapshotMessage = {
  type: "hardware_snapshot";
  status: HardwareStatus;
  diagnostics: HardwareDiagnostics;
};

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
