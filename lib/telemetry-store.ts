/**
 * Shared live robot telemetry (~10 Hz joint/state frames).
 *
 * Follows `/ws/telemetry`; falls back to REST polling while the socket is
 * down. One connection is shared by every component.
 */

import {
  fetchRobotTelemetry,
  telemetrySocketUrl,
  type RobotTelemetry,
  type RobotTelemetryMessage,
} from "@/lib/mirality-api";

export type TelemetryState = {
  online: boolean;
  telemetry: RobotTelemetry | null;
  error: string | null;
};

const RETRY_DELAY_MS = 3000;
const POLL_FALLBACK_MS = 2000;

const INITIAL_STATE: TelemetryState = { online: false, telemetry: null, error: null };

let state = INITIAL_STATE;
const listeners = new Set<() => void>();
let socket: WebSocket | null = null;
let retryTimer: ReturnType<typeof setTimeout> | null = null;
let generation = 0;

function setState(patch: Partial<TelemetryState>) {
  state = { ...state, ...patch };
  listeners.forEach((listener) => listener());
}

function scheduleRetry(current: number) {
  if (current !== generation) return;
  retryTimer = setTimeout(() => void connect(current), RETRY_DELAY_MS);
}

async function connect(current: number) {
  try {
    const telemetry = await fetchRobotTelemetry();
    if (current !== generation) return;
    setState({ online: true, telemetry, error: null });
    openSocket(current);
  } catch (error) {
    if (current !== generation) return;
    setState({
      online: false,
      telemetry: null,
      error: error instanceof Error ? error.message : "Mirality Core is not reachable",
    });
    scheduleRetry(current);
  }
}

function openSocket(current: number) {
  const ws = new WebSocket(telemetrySocketUrl());
  socket = ws;
  ws.onmessage = (event) => {
    if (current !== generation) return;
    try {
      const message = JSON.parse(event.data as string) as RobotTelemetryMessage;
      if (message.type === "robot_telemetry") {
        setState({ online: true, telemetry: message.telemetry, error: null });
      }
    } catch {
      // ignore malformed frames
    }
  };
  ws.onclose = () => {
    if (current !== generation) return;
    socket = null;
    // REST poll keeps telemetry fresh until the socket reconnects.
    retryTimer = setTimeout(() => void connect(current), POLL_FALLBACK_MS);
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

export function subscribeTelemetry(listener: () => void): () => void {
  listeners.add(listener);
  if (listeners.size === 1) start();
  return () => {
    listeners.delete(listener);
    if (listeners.size === 0) stop();
  };
}

export function getTelemetryState(): TelemetryState {
  return state;
}

export function getServerTelemetryState(): TelemetryState {
  return INITIAL_STATE;
}
