/** Pure helpers for the Control Robot telemetry dashboard. */

import type { CameraTelemetry, Mode, RobotTelemetry } from "@/lib/mirality-api";
import type { RobotVisualizationSource } from "@/lib/robot-visualization";

export type ControlRobotEvent = {
  key: string;
  severity: "info" | "warning" | "error";
  message: string;
  at: string;
};

export function visualizationSourceForMode(mode: Mode | null | undefined): RobotVisualizationSource | null {
  if (mode === "hardware") return "hardware";
  if (mode === "simulation" || mode === "mujoco") return "simulation";
  return null;
}

export function viewportConnected(telemetry: RobotTelemetry | null): boolean {
  if (!telemetry) return false;
  if (telemetry.source === "simulated") return true;
  return telemetry.connection === "connected" || telemetry.connection === "partial";
}

export function viewportStatusMessage(telemetry: RobotTelemetry | null): string {
  if (!telemetry) return "Telemetry unavailable — showing neutral model pose";
  if (telemetry.measurement_state === "error") {
    return telemetry.measurement_error
      ? `Hardware error — ${telemetry.measurement_error}`
      : "Hardware error — showing last valid pose";
  }
  if (telemetry.measurement_state === "unavailable" || telemetry.measurement_state === "not_checked") {
    return "Telemetry unavailable — showing neutral or last valid pose";
  }
  if (telemetry.measurement_state === "connecting") return "Connecting to hardware telemetry…";
  if (telemetry.connection === "disconnected") return "Robot disconnected — showing last valid pose";
  if (telemetry.connection === "unknown") return "Robot connection unknown — showing last valid pose";
  return "Waiting for measured robot positions…";
}

export function measurementStateLabel(telemetry: RobotTelemetry | null): string {
  if (!telemetry) return "Not checked";
  switch (telemetry.measurement_state) {
    case "available": return "Measured";
    case "stale": return "Telemetry stale";
    case "connecting": return "Connecting";
    case "unavailable": return "Telemetry unavailable";
    case "error": return "Error";
    default: return "Not checked";
  }
}

/** Events caused by a telemetry transition. Repeated identical states do not repeat events. */
export function transitionEvents(
  previous: RobotTelemetry | null,
  current: RobotTelemetry,
): Array<Omit<ControlRobotEvent, "at">> {
  const events: Array<Omit<ControlRobotEvent, "at">> = [];
  const add = (key: string, severity: ControlRobotEvent["severity"], message: string) =>
    events.push({ key, severity, message });

  if (previous?.connection !== current.connection) {
    if (current.connection === "connected" || current.connection === "partial") {
      add("robot-detected", "info", current.connection === "connected" ? "Robot detected" : "Robot partially detected");
    } else if (current.connection === "disconnected") {
      add("connection-lost", "warning", "Robot connection lost");
    }
  }
  if (current.source === "physical" && previous?.can.up !== current.can.up) {
    if (current.can.up === true) add("can-up", "info", "CAN interface available");
    if (current.can.up === false) add("can-down", "error", current.can.error ?? "CAN interface unavailable");
  }
  if (previous?.measurement_state !== current.measurement_state) {
    if (current.measurement_state === "available") {
      add("telemetry-available", "info", previous?.measurement_state === "stale" ? "Telemetry restored" : "Telemetry started");
    } else if (current.measurement_state === "stale") {
      add("telemetry-stale", "warning", "Telemetry stale");
    } else if (current.measurement_state === "error") {
      add("hardware-error", "error", current.measurement_error ?? "Hardware telemetry error");
    }
  }
  return events;
}

export function appendControlEvents(
  existing: ControlRobotEvent[],
  additions: Array<Omit<ControlRobotEvent, "at">>,
  at: string,
  limit = 10,
): ControlRobotEvent[] {
  if (additions.length === 0) return existing;
  const stamped = additions.map((event) => ({ ...event, at }));
  return [...stamped.reverse(), ...existing].slice(0, limit);
}

export function formatMaybeTime(value: string | null | undefined): string {
  return value ? new Date(value).toLocaleTimeString() : "never";
}

export function formatRad(value: number | null | undefined): string {
  return value === null || value === undefined ? "—" : `${value.toFixed(3)} rad`;
}

export function cameraPresenceLabel(camera: CameraTelemetry | undefined): string {
  if (!camera || camera.present === null) return "Not checked";
  return camera.present ? "Detected" : "Not detected";
}

export function cameraStreamLabel(camera: CameraTelemetry | undefined): string {
  if (!camera || camera.streaming === null || camera.streaming === undefined) return "Streaming unavailable";
  return camera.streaming ? "Streaming" : "Not streaming";
}

export function hasCommandedPositions(telemetry: RobotTelemetry | null): boolean {
  return telemetry?.motors.some((motor) => motor.commanded_position_rad !== null) ?? false;
}
