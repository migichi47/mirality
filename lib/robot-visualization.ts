/**
 * Source-independent joint mapping for the OpenArm 3D viewport.
 *
 * Positions are measured joint values in radians, ordered J1-J8. Null means
 * "not measured" and must be preserved; it is never replaced with zero.
 */

import {
  type RobotTelemetry,
  type TelemetrySource,
} from "@/lib/mirality-api";
import {
  getTelemetryState,
  subscribeTelemetry,
} from "@/lib/telemetry-store";

export type RobotVisualizationSource = "simulation" | "hardware";
export type RobotJointPositions = readonly (number | null)[];

export type RobotViewportDriver = {
  read: () => RobotJointPositions | null;
  subscribe: (listener: () => void) => () => void;
};

export const ARM_JOINT_NAMES = Array.from(
  { length: 7 },
  (_, i) => `openarm_right_joint${i + 1}`,
);
export const FINGER_JOINT = "openarm_right_finger_joint1";

// The uncontrolled left arm is held at the same home pose as the simulation.
export const OTHER_ARM_HOME: Record<string, number> = {
  openarm_left_joint4: Math.PI / 2,
};

export function telemetrySourceForVisualization(
  source: RobotVisualizationSource,
): TelemetrySource {
  return source === "hardware" ? "physical" : "simulated";
}

export function positionsFromTelemetry(
  telemetry: RobotTelemetry | null,
  source: RobotVisualizationSource,
): RobotJointPositions | null {
  if (!telemetry || telemetry.source !== telemetrySourceForVisualization(source)) {
    return null;
  }
  return Array.from({ length: 8 }, (_, index) => telemetry.motors[index]?.position_rad ?? null);
}

/** Imperative telemetry driver: joint updates do not trigger React renders. */
export function createTelemetryDriver(
  source: RobotVisualizationSource,
): RobotViewportDriver {
  return {
    read: () => positionsFromTelemetry(getTelemetryState().telemetry, source),
    subscribe: subscribeTelemetry,
  };
}
