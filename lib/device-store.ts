/** Shared centralized device-readiness state for every page. */

import {
  deviceSocketUrl,
  fetchDeviceReadiness,
  type DeviceReadiness,
  type DeviceReadinessMessage,
} from "@/lib/mirality-api";

export type DeviceReadinessStoreState = {
  online: boolean;
  readiness: DeviceReadiness | null;
  error: string | null;
};

const RETRY_DELAY_MS = 3000;
const POLL_FALLBACK_MS = 2000;
const INITIAL_STATE: DeviceReadinessStoreState = {
  online: false,
  readiness: null,
  error: null,
};

let state = INITIAL_STATE;
const listeners = new Set<() => void>();
let socket: WebSocket | null = null;
let retryTimer: ReturnType<typeof setTimeout> | null = null;
let generation = 0;

function setState(patch: Partial<DeviceReadinessStoreState>) {
  state = { ...state, ...patch };
  listeners.forEach((listener) => listener());
}

function scheduleRetry(current: number, delay = RETRY_DELAY_MS) {
  if (current !== generation) return;
  retryTimer = setTimeout(() => void connect(current), delay);
}

async function connect(current: number) {
  try {
    const readiness = await fetchDeviceReadiness();
    if (current !== generation) return;
    setState({ online: true, readiness, error: null });
    openSocket(current);
  } catch (error) {
    if (current !== generation) return;
    setState({
      online: false,
      readiness: null,
      error: error instanceof Error ? error.message : "device readiness is unavailable",
    });
    scheduleRetry(current);
  }
}

function openSocket(current: number) {
  const ws = new WebSocket(deviceSocketUrl());
  socket = ws;
  ws.onmessage = (event) => {
    if (current !== generation) return;
    try {
      const message = JSON.parse(event.data as string) as DeviceReadinessMessage;
      if (message.type === "device_readiness") {
        setState({ online: true, readiness: message.readiness, error: null });
      }
    } catch {
      // ignore malformed frames
    }
  };
  ws.onclose = () => {
    if (current !== generation) return;
    socket = null;
    scheduleRetry(current, POLL_FALLBACK_MS);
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

export function subscribeDeviceReadiness(listener: () => void): () => void {
  listeners.add(listener);
  if (listeners.size === 1) start();
  return () => {
    listeners.delete(listener);
    if (listeners.size === 0) stop();
  };
}

export function getDeviceReadinessState(): DeviceReadinessStoreState {
  return state;
}

export function getServerDeviceReadinessState(): DeviceReadinessStoreState {
  return INITIAL_STATE;
}
