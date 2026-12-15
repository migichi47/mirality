"use client";

import {
  getSimulationState,
  getServerSimulationState,
  subscribeSimulation,
  type SimulationState,
} from "@/lib/simulation-store";
import {
  getTelemetryState,
  getServerTelemetryState,
  subscribeTelemetry,
  type TelemetryState,
} from "@/lib/telemetry-store";
import { useSyncExternalStore } from "react";

export function useSimulation(): SimulationState {
  return useSyncExternalStore(subscribeSimulation, getSimulationState, getServerSimulationState);
}

export function useTelemetry(): TelemetryState {
  return useSyncExternalStore(subscribeTelemetry, getTelemetryState, getServerTelemetryState);
}
