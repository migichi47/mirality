/**
 * Leader-device state for the dashboard: paired phones, live connections and
 * pairing offers. Polls /api/leaders while the Leader Devices page is mounted.
 */

import {
  createPairingOffer,
  disconnectPhoneLeader,
  fetchLeaders,
  revokePhoneLeader,
  type LeaderInfo,
  type PairingOffer,
} from "@/lib/mirality-api";

export type LeadersState = {
  leaders: LeaderInfo[];
  offer: PairingOffer | null;
  busy: boolean;
  error: string | null;
};

const POLL_MS = 2000;

const INITIAL_STATE: LeadersState = { leaders: [], offer: null, busy: false, error: null };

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

export async function requestPairingOffer(): Promise<void> {
  setState({ busy: true, error: null });
  try {
    const offer = await createPairingOffer();
    setState({ busy: false, offer });
  } catch (error) {
    setState({ busy: false, error: error instanceof Error ? error.message : "offer failed" });
  }
}

export function clearPairingOffer(): void {
  setState({ offer: null });
}

async function refresh() {
  try {
    const { leaders } = await fetchLeaders();
    setState({ leaders });
  } catch {
    // the poll loop reports persistent failures
  }
}

export async function revokeLeader(leaderId: string): Promise<void> {
  setState({ busy: true, error: null });
  try {
    await revokePhoneLeader(leaderId);
    await refresh();
    setState({ busy: false });
  } catch (error) {
    setState({ busy: false, error: error instanceof Error ? error.message : "revoke failed" });
  }
}

export async function disconnectLeader(leaderId: string): Promise<void> {
  setState({ busy: true, error: null });
  try {
    await disconnectPhoneLeader(leaderId);
    await refresh();
    setState({ busy: false });
  } catch (error) {
    setState({ busy: false, error: error instanceof Error ? error.message : "disconnect failed" });
  }
}
