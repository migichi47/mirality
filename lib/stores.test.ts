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

const KER_STATUS = {
  device: "openarm-ker",
  leader: "ker",
  phase: "connected",
  usb: {
    checked: true,
    checked_at: new Date().toISOString(),
    platform_linux: true,
    usb_bus_visible: true,
    lsusb_available: true,
    lsusb_saw_device: true,
    device: {
      usb_id: "303a:4002",
      name: "OpenArm KER",
      sysfs_name: "1-2",
      busnum: 1,
      devnum: 3,
      dev_node: "/dev/bus/usb/001/003",
      readable: true,
      writable: true,
      accessible: true,
    },
    other_m5stack_id: null,
    attached_usb_ids: ["303a:4002"],
    hint: null,
  },
  ping: {
    attempted: true,
    ok: true,
    checked_at: new Date().toISOString(),
    duration_ms: 120,
    exit_code: 0,
    timed_out: false,
    usb_id: "303a:4002",
    firmware: "v1.0.0",
    hardware: "KER-v1.0.0",
    updated: "2025-01-01",
    packet_size_bytes: 34,
    fields: [],
    firmware_matches: true,
    error: null,
  },
  stream: {
    state: "stopped",
    pid: null,
    started_at: null,
    ended_at: null,
    exit_code: null,
    stop_requested: false,
    frames_received: 0,
    rate_hz: null,
    last_frame_at: null,
    stale: false,
    error: null,
    stderr_tail: [],
  },
  telemetry: null,
  updated_at: new Date().toISOString(),
  hint: null,
};

const KER_DIAGNOSTICS = {
  generated_at: new Date().toISOString(),
  platform_linux: true,
  usb: KER_STATUS.usb,
  checks: [],
  windows_usb_state: "unknown",
  setup_notes: [],
};

const KER_FRAME = {
  captured_at: new Date().toISOString(),
  rate_hz: 100.5,
  received: 42,
  lost: 0,
  checksum_errors: 0,
  channels: Array.from({ length: 16 }, (_, i) => ({
    id: i + 1,
    arm: i < 8 ? "right" : "left",
    joint: i % 8 === 7 ? "GRIP" : `J${(i % 8) + 1}`,
    angle_deg: 12.34,
  })),
  raw: null,
};

const DEVICE_READINESS = {
  mode: "simulation",
  simulated: true,
  provider: "mock",
  updated_at: new Date().toISOString(),
  overall_state: "partially_ready",
  physical_observation: "unavailable",
  teleoperation: "unavailable",
  recording: "unavailable",
  ker: { id: "ker", label: "KER Leader", required: true, state: "not_detected", message: "No KER", hint: null, checks: [] },
  can: { id: "can", label: "CAN-FD", required: true, state: "unavailable", message: "Virtual", hint: null, checks: [] },
  follower: { id: "follower", label: "OpenArm Follower", required: true, state: "unavailable", message: "Virtual", hint: null, checks: [] },
  cameras: { id: "cameras", label: "Cameras", required: false, state: "unavailable", message: "No cameras", hint: null, checks: [] },
  controller: { id: "controller", label: "Controller", required: true, state: "unavailable", message: "No controller", hint: null, checks: [] },
  camera_devices: [],
  robot_connection: "connected",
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

describe("ker store", () => {
  const kerRoutes = () =>
    routeFetch({
      "/api/ker/status": KER_STATUS,
      "/api/ker/diagnostics": KER_DIAGNOSTICS,
      "/api/ker/detect": KER_STATUS,
      "/api/ker/ping": KER_STATUS.ping,
      "/api/ker/stream/start": KER_STATUS.stream,
      "/api/ker/stream/stop": KER_STATUS.stream,
    });

  it("loads status and follows the ker websocket", async () => {
    vi.stubGlobal("fetch", kerRoutes());
    const store = await import("@/lib/ker-store");
    const unsubscribe = store.subscribeKer(() => {});
    await vi.waitFor(() => expect(store.getKerState().backend).toBe("online"));
    expect(store.getKerState().status?.phase).toBe("connected");
    expect(FakeWebSocket.instances[0].url).toContain("/ws/ker");

    FakeWebSocket.instances[0].emit({
      type: "ker_snapshot",
      status: {
        ...KER_STATUS,
        phase: "streaming",
        stream: { ...KER_STATUS.stream, state: "running", pid: 1234, frames_received: 42 },
        telemetry: KER_FRAME,
      },
    });
    await vi.waitFor(() => expect(store.getKerState().status?.phase).toBe("streaming"));
    expect(store.getKerState().status?.telemetry?.channels).toHaveLength(16);
    expect(store.getKerState().status?.telemetry?.rate_hz).toBeCloseTo(100.5);
    unsubscribe();
  });

  it("reports offline when the backend is unreachable", async () => {
    vi.stubGlobal("fetch", vi.fn(async () => { throw new Error("unreachable"); }));
    const store = await import("@/lib/ker-store");
    const unsubscribe = store.subscribeKer(() => {});
    await vi.waitFor(() => expect(store.getKerState().backend).toBe("offline"));
    expect(store.getKerState().status).toBeNull();
    unsubscribe();
  });

  it("keeps a detected-but-unpinged device distinct from connected", async () => {
    vi.stubGlobal(
      "fetch",
      routeFetch({
        "/api/ker/status": { ...KER_STATUS, phase: "usb_detected", ping: { ...KER_STATUS.ping, attempted: false, ok: null } },
        "/api/ker/diagnostics": KER_DIAGNOSTICS,
      }),
    );
    const store = await import("@/lib/ker-store");
    const unsubscribe = store.subscribeKer(() => {});
    await vi.waitFor(() => expect(store.getKerState().backend).toBe("online"));
    expect(store.getKerState().status?.phase).toBe("usb_detected");
    expect(store.getKerState().status?.ping.ok).toBeNull();
    unsubscribe();
  });

  it("surfaces stale telemetry flags from snapshots", async () => {
    vi.stubGlobal("fetch", kerRoutes());
    const store = await import("@/lib/ker-store");
    const unsubscribe = store.subscribeKer(() => {});
    await vi.waitFor(() => expect(store.getKerState().backend).toBe("online"));

    FakeWebSocket.instances[0].emit({
      type: "ker_snapshot",
      status: {
        ...KER_STATUS,
        phase: "stream_idle",
        stream: { ...KER_STATUS.stream, state: "running", stale: true },
      },
    });
    await vi.waitFor(() => expect(store.getKerState().status?.stream.stale).toBe(true));
    unsubscribe();
  });

  it("surfaces backend errors from actions without hiding status", async () => {
    vi.stubGlobal("fetch", routeFetch({
      "/api/ker/status": KER_STATUS,
      "/api/ker/diagnostics": KER_DIAGNOSTICS,
    }));
    const store = await import("@/lib/ker-store");
    const unsubscribe = store.subscribeKer(() => {});
    await vi.waitFor(() => expect(store.getKerState().backend).toBe("online"));

    // stream start is not in the route map → the backend returns an error.
    await store.startKerStream();
    expect(store.getKerState().error).toBeTruthy();
    expect(store.getKerState().status?.phase).toBe("connected");
    unsubscribe();
  });
});

describe("device readiness store", () => {
  it("loads central readiness and follows device websocket updates", async () => {
    vi.stubGlobal("fetch", routeFetch({ "/api/devices/readiness": DEVICE_READINESS }));
    const store = await import("@/lib/device-store");
    const unsubscribe = store.subscribeDeviceReadiness(() => {});
    await vi.waitFor(() => expect(store.getDeviceReadinessState().online).toBe(true));
    expect(store.getDeviceReadinessState().readiness?.follower.state).toBe("unavailable");
    expect(FakeWebSocket.instances[0].url).toContain("/ws/devices");

    FakeWebSocket.instances[0].emit({
      type: "device_readiness",
      readiness: {
        ...DEVICE_READINESS,
        overall_state: "ready",
        ker: { ...DEVICE_READINESS.ker, state: "ready" },
        can: { ...DEVICE_READINESS.can, state: "ready" },
        follower: { ...DEVICE_READINESS.follower, state: "ready" },
      },
    });
    await vi.waitFor(() =>
      expect(store.getDeviceReadinessState().readiness?.overall_state).toBe("ready"),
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
