import { describe, expect, it } from "vitest";

import {
  cameraPresenceLabel,
  cameraStreamLabel,
  hasCommandedPositions,
  measurementStateLabel,
  transitionEvents,
  viewportConnected,
  visualizationSourceForMode,
} from "@/lib/control-robot";
import type { CameraTelemetry, MotorTelemetry, RobotTelemetry } from "@/lib/mirality-api";
import {
  ARM_JOINT_NAMES,
  FINGER_JOINT,
  positionsFromTelemetry,
} from "@/lib/robot-visualization";

function motor(id: number, position: number | null, overrides: Partial<MotorTelemetry> = {}): MotorTelemetry {
  return {
    id,
    joint: `J${id}`,
    detected: position !== null,
    responding: position !== null,
    enabled: false,
    position_rad: position,
    velocity_rad_s: null,
    acceleration_rad_s2: null,
    torque_nm: null,
    control: null,
    commanded_position_rad: null,
    position_error_rad: null,
    temperature_mos_c: null,
    temperature_rotor_c: null,
    fault: null,
    last_feedback_at: position === null ? null : new Date().toISOString(),
    source: "physical",
    ...overrides,
  };
}

function camera(side: string, present: boolean | null, streaming: boolean | null): CameraTelemetry {
  return {
    side,
    id: `wrist_${side}`,
    name: `${side} wrist camera`,
    role: `wrist_${side}`,
    device: `/dev/camera_wrist_${side}`,
    stable_id: null,
    present,
    streaming,
    fps: null,
    width: null,
    height: null,
    frame_count: null,
    last_frame_at: null,
    error: null,
    source: "physical",
  };
}

function telemetry(overrides: Partial<RobotTelemetry> = {}): RobotTelemetry {
  return {
    mode: "hardware",
    simulated: false,
    provider: "openarm",
    source: "physical",
    captured_at: new Date().toISOString(),
    measurement_state: "available",
    measurement_error: null,
    last_measured_at: new Date().toISOString(),
    stale_after_s: 1,
    connection: "connected",
    operational: "idle",
    calibration_state: "unknown",
    motors: Array.from({ length: 8 }, (_, i) => motor(i + 1, 0)),
    can: {
      interface: "can0",
      exists: true,
      up: true,
      state: "ERROR-ACTIVE",
      fd: true,
      bitrate: 1_000_000,
      data_bitrate: 5_000_000,
      restart_ms: 100,
      last_success_at: null,
      error: null,
      source: "physical",
    },
    leader: {
      type: "ker",
      present: false,
      streaming: false,
      rate_hz: null,
      channels: null,
      last_data_at: null,
      error: null,
      source: "physical",
    },
    cameras: [camera("right", true, null), camera("left", false, null)],
    gripper: null,
    ee_position: null,
    sim_time_s: null,
    contacts: null,
    ...overrides,
  };
}

describe("robot visualization joint mapping", () => {
  it("maps J1-J8 in order and preserves measured zero values", () => {
    const motors = [0, 0.1, -0.2, 0.3, -0.4, 0.5, -0.6, -0.7854].map((position, i) => motor(i + 1, position));
    const positions = positionsFromTelemetry(telemetry({ motors }), "hardware");
    expect(positions).toEqual([0, 0.1, -0.2, 0.3, -0.4, 0.5, -0.6, -0.7854]);
    expect(positions?.[0]).toBe(0);
    expect(ARM_JOINT_NAMES).toHaveLength(7);
    expect(FINGER_JOINT).toBe("openarm_right_finger_joint1");
  });

  it("keeps null measurements null and never substitutes zero", () => {
    const motors = Array.from({ length: 8 }, (_, i) => motor(i + 1, null));
    motors[2] = motor(3, 0);
    expect(positionsFromTelemetry(telemetry({ motors }), "hardware")).toEqual([
      null, null, 0, null, null, null, null, null,
    ]);
  });

  it("does not mix simulated and physical visualization sources", () => {
    expect(positionsFromTelemetry(telemetry({ source: "simulated" }), "hardware")).toBeNull();
    expect(positionsFromTelemetry(telemetry({ source: "physical" }), "simulation")).toBeNull();
    expect(positionsFromTelemetry(null, "hardware")).toBeNull();
  });

  it("uses the URDF joint naming convention for the right arm", () => {
    expect(ARM_JOINT_NAMES[0]).toBe("openarm_right_joint1");
    expect(ARM_JOINT_NAMES[6]).toBe("openarm_right_joint7");
  });
});

describe("control robot state derivation", () => {
  it("maps runtime modes to visualization sources", () => {
    expect(visualizationSourceForMode("hardware")).toBe("hardware");
    expect(visualizationSourceForMode("simulation")).toBe("simulation");
    expect(visualizationSourceForMode("mujoco")).toBe("simulation");
  });

  it("distinguishes disconnected, stale and measured telemetry", () => {
    expect(viewportConnected(telemetry({ connection: "disconnected" }))).toBe(false);
    expect(viewportConnected(telemetry({ connection: "partial" }))).toBe(true);
    expect(measurementStateLabel(telemetry({ measurement_state: "stale" }))).toBe("Telemetry stale");
    expect(measurementStateLabel(telemetry({ measurement_state: "error" }))).toBe("Error");
  });

  it("simulation visualization is connected only for simulated telemetry", () => {
    expect(viewportConnected(telemetry({ source: "simulated", connection: "unknown" }))).toBe(true);
  });

  it("emits transition events without repeating identical states", () => {
    const disconnected = telemetry({ connection: "disconnected", measurement_state: "unavailable" });
    const connected = telemetry({ connection: "connected", measurement_state: "available" });
    const first = transitionEvents(disconnected, connected);
    expect(first.map((event) => event.message)).toContain("Robot detected");
    expect(first.map((event) => event.message)).toContain("Telemetry started");
    expect(transitionEvents(connected, connected)).toEqual([]);

    const stale = { ...connected, measurement_state: "stale" as const };
    expect(transitionEvents(connected, stale).map((event) => event.message)).toContain("Telemetry stale");
    const restored = transitionEvents(stale, connected);
    expect(restored.map((event) => event.message)).toContain("Telemetry restored");
  });

  it("does not report physical CAN events for simulated telemetry", () => {
    const simulated = telemetry({
      source: "simulated",
      can: { ...telemetry().can, exists: null, up: false, source: "simulated" },
    });
    expect(transitionEvents(null, simulated).some((event) => event.key === "can-down")).toBe(false);
  });

  it("represents camera detection separately from streaming", () => {
    expect(cameraPresenceLabel(camera("right", true, null))).toBe("Detected");
    expect(cameraStreamLabel(camera("right", true, null))).toBe("Streaming unavailable");
    expect(cameraStreamLabel(camera("right", true, true))).toBe("Streaming");
    expect(cameraPresenceLabel(camera("right", false, null))).toBe("Not detected");
  });

  it("only shows command comparison when commanded positions genuinely exist", () => {
    expect(hasCommandedPositions(telemetry())).toBe(false);
    const motors = telemetry().motors;
    motors[0] = motor(1, 0.1, { commanded_position_rad: 0.2, position_error_rad: 0.1 });
    expect(hasCommandedPositions(telemetry({ motors }))).toBe(true);
  });
});
