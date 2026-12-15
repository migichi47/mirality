/**
 * Node-only tests for the shared backend stores and status derivation.
 * fetch and WebSocket are stubbed; no DOM involved.
 */

import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

class FakeWebSocket {
  static instances: FakeWebSocket[] = [];
  url: string;
  onmessage: ((event: { data: string }) => void) | null = null;
  onclose: (() => void) | null = null;
  onerror: ((error: unknown) => void) | null = null;
  closed = false;

  constructor(url: string) {
    this.url = url;
    FakeWebSocket.instances.push(this);
  }
  close() {
    this.closed = true;
  }
  emit(data: unknown) {
    this.onmessage?.({ data: JSON.stringify(data) });
  }
  serverClose() {
    this.onclose?.();
  }
}

function jsonResponse(body: unknown, status = 200): Response {
  return new Response(JSON.stringify(body), {
    status,
    headers: { "Content-Type": "application/json" },
  });
}

const STATUS = {
  mode: "simulation",
  simulated: true,
  provider: "mock",
  robot: {
    name: "OpenArm 2.0",
    type: "pedestal",
    connection: "connected",
    can_interface: "can0",
    motors: { expected: 8, detected: 8, responding_count: 8, responding: true, missing_ids: [] },
    calibrated: false,
    enabled: false,
    operational: "idle",
    calibration_state: "uncalibrated",
  },
  leader: { type: "ker", connected: true, streaming: true },
  cameras: { right: true, left: true },
  cycle: 1,
  updated_at: new Date().toISOString(),
};

const DIAGNOSTICS = {
  mode: "simulation",
  simulated: true,
  provider: "mock",
  robot_connection: "connected",
  checks: [],
  motors: [],
  tools: {},
  cycle: 1,
  updated_at: new Date().toISOString(),
};

const TELEMETRY = {
  mode: "simulation",
  simulated: true,
  provider: "mock",
  source: "simulated",
  captured_at: new Date().toISOString(),
  connection: "connected",
  operational: "idle",
  calibration_state: "uncalibrated",
  motors: [],
  can: { interface: "can0", exists: true, up: true, source: "simulated" },
  leader: { type: "ker", present: true, streaming: true, source: "simulated" },
  cameras: [],
  gripper: null,
  ee_position: null,
  sim_time_s: null,
  contacts: null,
};

const SIM_STATUS = {
  active: true,
  state: "running",
  scene: "pedestal",
  model: "openarm_v2_pedestal",
  arm: "right",
  sim_time_s: 12.5,
  physics_hz: 1000,
  realtime_rate: 1000,
  contacts: 0,
  targets: [0, 0, 0, 1.5708, 0, 0, 0, 0],
  limits: [{ joint: "J1", min: -1.4, max: 3.49 }],
  actions: ["lift", "home"],
  error: null,
  simulated: true,
};

function routeFetch(map: Record<string, unknown>) {
  return vi.fn(async (input: RequestInfo | URL) => {
    const url = typeof input === "string" ? input : input instanceof URL ? input.href : input.url;
    const path = new URL(url).pathname;
    if (path in map) return jsonResponse(map[path]);
    return jsonResponse({ detail: "not found" }, 404);
  });
}

beforeEach(() => {
  vi.resetModules();
  FakeWebSocket.instances = [];
  vi.stubGlobal("WebSocket", FakeWebSocket);
});

afterEach(() => {
  vi.unstubAllGlobals();
});

describe("hardware store", () => {
  it("loads status and follows the hardware websocket", async () => {
    vi.stubGlobal(
      "fetch",
      routeFetch({
        "/api/hardware/status": STATUS,
        "/api/hardware/diagnostics": DIAGNOSTICS,
      }),
    );
    const store = await import("@/lib/hardware-store");
    const unsubscribe = store.subscribeHardware(() => {});
    await vi.waitFor(() => expect(store.getHardwareState().backend).toBe("online"));
    expect(store.getHardwareState().status?.robot.connection).toBe("connected");

    FakeWebSocket.instances[0].emit({
      type: "hardware_snapshot",
      status: { ...STATUS, robot: { ...STATUS.robot, connection: "partial" } },
      diagnostics: DIAGNOSTICS,
    });
    await vi.waitFor(() =>
      expect(store.getHardwareState().status?.robot.connection).toBe("partial"),
    );
    unsubscribe();
  });

  it("reports offline when the backend is unreachable", async () => {
    vi.stubGlobal("fetch", vi.fn(async () => { throw new Error("unreachable"); }));
    const store = await import("@/lib/hardware-store");
    const unsubscribe = store.subscribeHardware(() => {});
    await vi.waitFor(() => expect(store.getHardwareState().backend).toBe("offline"));
    expect(store.getHardwareState().status).toBeNull();
    unsubscribe();
  });
});

describe("indicator state", () => {
  it("distinguishes backend offline from robot disconnected", async () => {
    const { indicatorState } = await import("@/components/hardware/use-hardware");
    expect(indicatorState({ backend: "offline", status: null, diagnostics: null, error: null, refreshing: false })).toBe("offline");
    expect(indicatorState({ backend: "connecting", status: null, diagnostics: null, error: null, refreshing: false })).toBe("connecting");
    expect(
      indicatorState({ backend: "online", status: STATUS as never, diagnostics: null, error: null, refreshing: false }),
    ).toBe("connected");
  });
});

describe("telemetry store", () => {
  it("follows the telemetry websocket", async () => {
    vi.stubGlobal("fetch", routeFetch({ "/api/robot/telemetry": TELEMETRY }));
    const store = await import("@/lib/telemetry-store");
    const unsubscribe = store.subscribeTelemetry(() => {});
    await vi.waitFor(() => expect(store.getTelemetryState().online).toBe(true));
    expect(FakeWebSocket.instances[0].url).toContain("/ws/telemetry");

    FakeWebSocket.instances[0].emit({
      type: "robot_telemetry",
      telemetry: { ...TELEMETRY, sim_time_s: 42 },
    });
    await vi.waitFor(() =>
      expect(store.getTelemetryState().telemetry?.sim_time_s).toBe(42),
    );
    unsubscribe();
  });
});

describe("simulation store", () => {
  it("polls status and sends targets", async () => {
    const fetchMock = routeFetch({
      "/api/simulation/status": SIM_STATUS,
      "/api/simulation/targets": { ok: true, message: "applied", status: SIM_STATUS },
    });
    vi.stubGlobal("fetch", fetchMock);
    const store = await import("@/lib/simulation-store");
    const unsubscribe = store.subscribeSimulation(() => {});
    await vi.waitFor(() => expect(store.getSimulationState().available).toBe(true));
    expect(store.getSimulationState().status?.state).toBe("running");

    await store.simTargets([0.1, 0, 0, 1.57, 0, 0, 0, 0]);
    const calls = fetchMock.mock.calls.map((c) => String(c[0]));
    expect(calls.some((u) => u.includes("/api/simulation/targets"))).toBe(true);
    unsubscribe();
  });

  it("marks unavailable when the backend has no simulation", async () => {
    vi.stubGlobal(
      "fetch",
      vi.fn(async () => jsonResponse({ detail: "No simulation is active" }, 409)),
    );
    const store = await import("@/lib/simulation-store");
    const unsubscribe = store.subscribeSimulation(() => {});
    await vi.waitFor(() => expect(store.getSimulationState().available).toBe(false));
    expect(store.getSimulationState().status).toBeNull();
    unsubscribe();
  });
});
