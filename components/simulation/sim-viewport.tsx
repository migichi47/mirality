"use client";

/**
 * Simulation-mode OpenArm viewport. Rendering is shared with the physical
 * robot viewer; this wrapper selects only simulated telemetry.
 */

import { OpenArmViewport } from "@/components/robot/openarm-viewport";
import { createTelemetryDriver } from "@/lib/robot-visualization";
import { useMemo } from "react";

export function SimViewport() {
  const driver = useMemo(() => createTelemetryDriver("simulation"), []);
  return (
    <OpenArmViewport
      driver={driver}
      source="simulation"
      connected
      stale={false}
      label="OpenArm 2.0 · MuJoCo simulation"
    />
  );
}
