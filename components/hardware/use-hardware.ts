"use client";

import {
  getHardwareState,
  getServerHardwareState,
  subscribeHardware,
  type HardwareState,
} from "@/lib/hardware-store";
import type { RobotConnectionState } from "@/components/robot-connection-status";
import { useSyncExternalStore } from "react";

export function useHardware(): HardwareState {
  return useSyncExternalStore(subscribeHardware, getHardwareState, getServerHardwareState);
}

/** What the connection indicator should show, including an unreachable backend. */
export function indicatorState(hardware: HardwareState): RobotConnectionState {
  if (hardware.backend === "offline") return "offline";
  if (hardware.backend === "connecting" || !hardware.status) return "connecting";
  return hardware.status.robot.connection;
}
