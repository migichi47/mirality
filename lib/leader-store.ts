/**
 * Leader-device state for the dashboard. Polls /api/leaders while the Leader
 * Devices page is mounted.
 */

import { fetchLeaders, type LeaderInfo } from "@/lib/mirality-api";

export type LeadersState = {
  leaders: LeaderInfo[];
  error: string | null;
};

const POLL_MS = 2000;

const INITIAL_STATE: LeadersState = { leaders: [], error: null };

let state = INITIAL_STATE;
const listeners = new Set<() => void>();
let pollTimer: ReturnType<typeof setTimeout> | null = null;
let generation = 0;

function setState(patch: Partial<LeadersState>) {
  state = { ...state, ...patch };
  listeners.forEach((listener) => listener());
}

async function poll(current: number) {
  try {
    const { leaders } = await fetchLeaders();
    if (current !== generation) return;
    setState({ leaders, error: null });
  } catch (error) {
    if (current !== generation) return;
    setState({ error: error instanceof Error ? error.message : "failed to load leaders" });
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

export function subscribeLeaders(listener: () => void): () => void {
  listeners.add(listener);
  if (listeners.size === 1) start();
  return () => {
    listeners.delete(listener);
    if (listeners.size === 0) stop();
  };
}

export function getLeadersState(): LeadersState {
  return state;
}

export function getServerLeadersState(): LeadersState {
  return INITIAL_STATE;
}
