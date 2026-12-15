/**
 * Shared simulation status (engine state, targets, joint limits).
 *
 * Command responses carry the full status, and a slow poll keeps it fresh
 * while the sim page is mounted. 404/409 = no simulation active in this mode.
 */

import {
  fetchSimulationStatus,
  sendSimAction,
  sendSimCommand,
  sendSimGripper,
  sendSimTargets,
  type SimCommandAction,
  type SimulationStatus,
} from "@/lib/mirality-api";

export type SimulationState = {
  available: boolean;
  status: SimulationStatus | null;
  busy: boolean;
  error: string | null;
};

const POLL_MS = 1500;

const INITIAL_STATE: SimulationState = { available: false, status: null, busy: false, error: null };

let state = INITIAL_STATE;
const listeners = new Set<() => void>();
let pollTimer: ReturnType<typeof setTimeout> | null = null;
let generation = 0;

function setState(patch: Partial<SimulationState>) {
  state = { ...state, ...patch };
  listeners.forEach((listener) => listener());
}

async function poll(current: number) {
  try {
    const status = await fetchSimulationStatus();
    if (current !== generation) return;
    setState({ available: true, status, error: null });
  } catch (error) {
    if (current !== generation) return;
    setState({
      available: false,
      status: null,
      error: error instanceof Error ? error.message : "simulation is not active",
    });
  }
  pollTimer = setTimeout(() => void poll(current), POLL_MS);
}

function start() {
  generation += 1;
  state = INITIAL_STATE;
  void poll(generation);
}

function stop() {
  generation += 1;
  if (pollTimer) clearTimeout(pollTimer);
  pollTimer = null;
}

export function subscribeSimulation(listener: () => void): () => void {
  listeners.add(listener);
  if (listeners.size === 1) start();
  return () => {
    listeners.delete(listener);
    if (listeners.size === 0) stop();
  };
}

export function getSimulationState(): SimulationState {
  return state;
}

export function getServerSimulationState(): SimulationState {
  return INITIAL_STATE;
}

async function runCommand(action: Promise<{ status: SimulationStatus }>) {
  if (state.busy) return;
  setState({ busy: true, error: null });
  try {
    const response = await action;
    setState({ busy: false, available: true, status: response.status });
  } catch (error) {
    setState({
      busy: false,
      error: error instanceof Error ? error.message : "simulation command failed",
    });
  }
}

export const simCommand = (action: SimCommandAction) => runCommand(sendSimCommand(action));
export const simTargets = (targets: number[]) => runCommand(sendSimTargets(targets));
export const simGripper = (command: { position?: number; action?: "open" | "close" }) =>
  runCommand(sendSimGripper(command));
export const simAction = (name: "lift" | "home") => runCommand(sendSimAction(name));
