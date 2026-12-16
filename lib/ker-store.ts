/**
 * Shared live KER leader-device state for the dashboard.
 *
 * Loads the initial state over REST, then follows `/ws/ker`. One connection is
 * shared by every component, and it is only open while at least one component
 * is subscribed. Mirrors `hardware-store.ts`.
 */

import {
  fetchKerDiagnostics,
  fetchKerStatus,
  kerDetect,
  kerPing,
  kerSocketUrl,
  kerStreamStart,
  kerStreamStop,
  type KerDiagnostics,
  type KerSnapshotMessage,
  type KerStatus,
} from "@/lib/mirality-api";

export type BackendState = "connecting" | "online" | "offline";

export type KerAction = "detect" | "diagnostics" | "ping" | "stream_start" | "stream_stop";

export type KerStoreState = {
  backend: BackendState;
  status: KerStatus | null;
  diagnostics: KerDiagnostics | null;
  error: string | null;
  /** The action currently in flight, if any. */
  busy: KerAction | null;
};

const RETRY_DELAY_MS = 3000;

const INITIAL_STATE: KerStoreState = {
  backend: "connecting",
  status: null,
  diagnostics: null,
  error: null,
  busy: null,
};

let state = INITIAL_STATE;
const listeners = new Set<() => void>();
let socket: WebSocket | null = null;
let retryTimer: ReturnType<typeof setTimeout> | null = null;
let generation = 0;

function setState(patch: Partial<KerStoreState>) {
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
      fetchKerStatus(),
      fetchKerDiagnostics(),
    ]);
    if (current !== generation) return;
    setState({ backend: "online", status, diagnostics, error: null });
    openSocket(current);
  } catch (error) {
    if (current !== generation) return;
    // KER state is dropped: a status from an unreachable backend must not look current.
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
  const ws = new WebSocket(kerSocketUrl());
  socket = ws;
  ws.onmessage = (event) => {
    if (current !== generation) return;
    try {
      const message = JSON.parse(event.data as string) as KerSnapshotMessage;
      if (message.type === "ker_snapshot") {
        setState({ backend: "online", status: message.status, error: null });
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

export function subscribeKer(listener: () => void): () => void {
  listeners.add(listener);
  if (listeners.size === 1) start();
  return () => {
    listeners.delete(listener);
    if (listeners.size === 0) stop();
  };
}

export function getKerState(): KerStoreState {
  return state;
}

export function getServerKerState(): KerStoreState {
  return INITIAL_STATE;
}

function actionError(error: unknown, fallback: string): string {
  return error instanceof Error ? error.message : fallback;
}

/** Re-runs USB detection (sysfs + lsusb). Read-only. */
export async function runKerDetect(): Promise<void> {
  if (state.busy || state.backend !== "online") return;
  setState({ busy: "detect" });
  try {
    const status = await kerDetect();
    setState({ status, busy: null });
  } catch (error) {
    setState({ busy: null, error: actionError(error, "Device check failed") });
  }
}

/** Re-runs the dependency/permission diagnostics without touching the device. */
export async function runKerDiagnostics(): Promise<void> {
  if (state.busy || state.backend !== "online") return;
  setState({ busy: "diagnostics" });
  try {
    const diagnostics = await fetchKerDiagnostics();
    setState({ diagnostics, busy: null });
  } catch (error) {
    setState({ busy: null, error: actionError(error, "Diagnostics failed") });
  }
}

/** Runs `openarm-ker-cli ping` on the backend. Read-only. */
export async function runKerPing(): Promise<void> {
  if (state.busy || state.backend !== "online") return;
  setState({ busy: "ping" });
  try {
    const ping = await kerPing();
    setState({ status: state.status ? { ...state.status, ping } : null, busy: null });
  } catch (error) {
    setState({ busy: null, error: actionError(error, "Ping failed") });
  }
}

/** Starts the single managed `openarm-ker-cli stream` process. */
export async function startKerStream(): Promise<void> {
  if (state.busy || state.backend !== "online") return;
  setState({ busy: "stream_start" });
  try {
    await kerStreamStart();
    // The websocket snapshot carries the new state; clear busy only.
    setState({ busy: null });
  } catch (error) {
    setState({ busy: null, error: actionError(error, "Stream start failed") });
  }
}

/** Stops the managed stream cleanly. */
export async function stopKerStream(): Promise<void> {
  if (state.busy || state.backend !== "online") return;
  setState({ busy: "stream_stop" });
  try {
    await kerStreamStop();
    setState({ busy: null });
  } catch (error) {
    setState({ busy: null, error: actionError(error, "Stream stop failed") });
  }
}
