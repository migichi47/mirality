/**
 * Shared live hardware state for the dashboard.
 *
 * Loads the initial state over REST, then follows `/ws/hardware`. One
 * connection is shared by every component, and it is only open while at least
 * one component is subscribed.
 */

import {
  fetchHardwareDiagnostics,
  fetchHardwareStatus,
  hardwareSocketUrl,
  refreshHardware,
  type HardwareDiagnostics,
  type HardwareSnapshotMessage,
  type HardwareStatus,
} from "@/lib/mirality-api";

export type BackendState = "connecting" | "online" | "offline";

export type HardwareState = {
  backend: BackendState;
  status: HardwareStatus | null;
  diagnostics: HardwareDiagnostics | null;
  error: string | null;
  refreshing: boolean;
};

const RETRY_DELAY_MS = 3000;

const INITIAL_STATE: HardwareState = {
  backend: "connecting",
  status: null,
  diagnostics: null,
  error: null,
  refreshing: false,
};

let state = INITIAL_STATE;
const listeners = new Set<() => void>();
let socket: WebSocket | null = null;
let retryTimer: ReturnType<typeof setTimeout> | null = null;
let generation = 0;

function setState(patch: Partial<HardwareState>) {
  state = { ...state, ...patch };
  listeners.forEach((listener) => listener());
}

function scheduleRetry(current: number) {
  if (current !== generation) return;
  retryTimer = setTimeout(() => void connect(current), RETRY_DELAY_MS);
}

async function connect(current: number) {
  try {
    const [status, diagnostics] = await Promise.all([
      fetchHardwareStatus(),
      fetchHardwareDiagnostics(),
    ]);
    if (current !== generation) return;
    setState({ backend: "online", status, diagnostics, error: null });
    openSocket(current);
  } catch (error) {
    if (current !== generation) return;
    // Hardware state is dropped: a status from an unreachable backend must not look current.
    setState({
      backend: "offline",
      status: null,
      diagnostics: null,
      error: error instanceof Error ? error.message : "Mirality Core is not reachable",
    });
    scheduleRetry(current);
  }
}

function openSocket(current: number) {
  const ws = new WebSocket(hardwareSocketUrl());
  socket = ws;
  ws.onmessage = (event) => {
    if (current !== generation) return;
    try {
      const message = JSON.parse(event.data as string) as HardwareSnapshotMessage;
      if (message.type === "hardware_snapshot") {
        setState({
          backend: "online",
          status: message.status,
          diagnostics: message.diagnostics,
          error: null,
        });
      }
    } catch {
      // ignore malformed frames
    }
  };
  ws.onclose = () => {
    if (current !== generation) return;
    socket = null;
    void connect(current);
  };
}

function start() {
  generation += 1;
  state = INITIAL_STATE;
  void connect(generation);
}

function stop() {
  generation += 1;
  if (retryTimer) clearTimeout(retryTimer);
  retryTimer = null;
  socket?.close();
  socket = null;
}

export function subscribeHardware(listener: () => void): () => void {
  listeners.add(listener);
  if (listeners.size === 1) start();
  return () => {
    listeners.delete(listener);
    if (listeners.size === 0) stop();
  };
}

export function getHardwareState(): HardwareState {
  return state;
}

export function getServerHardwareState(): HardwareState {
  return INITIAL_STATE;
}

export async function recheckHardware(): Promise<void> {
  if (state.refreshing || state.backend !== "online") return;
  setState({ refreshing: true });
  try {
    const diagnostics = await refreshHardware();
    setState({ diagnostics, refreshing: false });
  } catch (error) {
    setState({
      refreshing: false,
      error: error instanceof Error ? error.message : "Re-check failed",
    });
  }
}
