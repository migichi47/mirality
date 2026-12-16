"use client";

/** Control Robot dashboard: read-only physical/simulated telemetry visualization. */

import { useHardware } from "@/components/hardware/use-hardware";
import { JointTelemetry } from "@/components/hardware/joint-telemetry";
import { OpenArmViewport } from "@/components/robot/openarm-viewport";
import { SimPanel } from "@/components/simulation/sim-panel";
import { useTelemetry } from "@/components/simulation/use-simulation";
import {
  appendControlEvents,
  cameraPresenceLabel,
  cameraStreamLabel,
  formatMaybeTime,
  formatRad,
  measurementStateLabel,
  transitionEvents,
  viewportConnected,
  viewportStatusMessage,
  visualizationSourceForMode,
  type ControlRobotEvent,
} from "@/lib/control-robot";
import {
  fetchOperatingMode,
  requestTeleoperationStart,
  requestTeleoperationStop,
  switchOperatingMode,
  type MotorTelemetry,
  type OperatingMode,
  type OperatingModeStatus,
  type RobotTelemetry,
} from "@/lib/mirality-api";
import { createTelemetryDriver, type RobotViewportDriver } from "@/lib/robot-visualization";
import {
  Activity,
  Bot,
  Camera,
  CircleAlert,
  CircleCheck,
  CircleHelp,
  ClipboardList,
  Cpu,
  Hand,
  Network,
  Play,
  Square,
  TriangleAlert,
} from "lucide-react";
import Link from "next/link";
import { useEffect, useMemo, useRef, useState } from "react";

const EMPTY_DRIVER: RobotViewportDriver = {
  read: () => null,
  subscribe: () => () => {},
};

function titleCase(value: string): string {
  return value.replaceAll("_", " ").replace(/\b\w/g, (char) => char.toUpperCase());
}

function ModeBadge({ telemetry }: { telemetry: RobotTelemetry | null }) {
  const hardware = telemetry?.source === "physical";
  return (
    <span className={`inline-flex items-center gap-1.5 rounded-full border px-2 py-0.5 text-xs font-medium ${
      hardware ? "border-primary/60 bg-primary/10" : "border-gold/50 bg-gold/10"
    }`}>
      <span className={`size-2 rounded-full ${hardware ? "bg-primary" : "bg-gold"}`} />
      {hardware ? "Hardware mode" : telemetry ? "Simulation mode" : "Mode unavailable"}
    </span>
  );
}

function StatusCard({ telemetry }: { telemetry: RobotTelemetry | null }) {
  const canState = telemetry?.source === "simulated"
    ? "Virtual / not applicable"
    : telemetry?.can.up === true
      ? `UP${telemetry.can.state ? ` · ${telemetry.can.state}` : ""}`
      : telemetry?.can.up === false
        ? telemetry.can.error ?? "Unavailable"
        : "Unknown";
  return (
    <section className="rounded-2xl border border-border bg-surface p-5">
      <div className="flex flex-wrap items-center justify-between gap-3">
        <div className="flex items-center gap-2.5">
          <Bot className="size-4 text-muted" aria-hidden="true" />
          <h2 className="text-sm font-semibold text-foreground">OpenArm 2.0 · pedestal</h2>
        </div>
        <ModeBadge telemetry={telemetry} />
      </div>
      <dl className="mt-4 grid grid-cols-2 gap-3">
        {[
          ["Robot connection", telemetry ? titleCase(telemetry.connection) : "Not checked"],
          ["Measurement", measurementStateLabel(telemetry)],
          ["Last telemetry", formatMaybeTime(telemetry?.captured_at)],
          ["Last measured", formatMaybeTime(telemetry?.last_measured_at)],
          ["CAN bus", canState],
          ["Provider", telemetry?.provider ?? "unknown"],
        ].map(([label, value]) => (
          <div key={label} className="rounded-xl border border-border bg-surface-2/60 px-3 py-2">
            <dt className="text-xs text-muted">{label}</dt>
            <dd className="mt-0.5 break-words text-sm font-medium text-foreground">{value}</dd>
          </div>
        ))}
      </dl>
      {telemetry?.measurement_error && (
        <p className="mt-3 rounded-xl border border-red-500/30 bg-red-500/10 px-3 py-2 font-mono text-xs text-red-500">
          {telemetry.measurement_error}
        </p>
      )}
    </section>
  );
}

function CommandedTable({ motors }: { motors: MotorTelemetry[] }) {
  return (
    <div className="mt-3 overflow-x-auto">
      <table className="w-full min-w-[24rem] text-xs">
        <thead>
          <tr className="border-b border-border text-left text-[10px] uppercase tracking-wide text-muted">
            <th className="py-1.5 pr-3 font-medium">Joint</th>
            <th className="py-1.5 pr-3 text-right font-medium">Target (rad)</th>
            <th className="py-1.5 pr-3 text-right font-medium">Measured (rad)</th>
            <th className="py-1.5 text-right font-medium">Error (rad)</th>
          </tr>
        </thead>
        <tbody className="divide-y divide-border/60">
          {motors.map((motor) => (
            <tr key={motor.id}>
              <td className="py-2 pr-3 font-medium text-foreground">{motor.joint}</td>
              <td className="py-2 pr-3 text-right font-mono text-muted">{motor.commanded_position_rad?.toFixed(3) ?? "—"}</td>
              <td className="py-2 pr-3 text-right font-mono text-foreground">{motor.position_rad?.toFixed(3) ?? "—"}</td>
              <td className="py-2 text-right font-mono text-muted">{motor.position_error_rad?.toFixed(3) ?? "—"}</td>
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  );
}

function CommandMeasurementCard({ telemetry }: { telemetry: RobotTelemetry | null }) {
  const motors = telemetry?.motors ?? [];
  const anyCommanded = motors.some((motor) => motor.commanded_position_rad !== null);
  return (
    <section className="rounded-2xl border border-border bg-surface p-5">
      <div className="flex items-center gap-2.5">
        <Activity className="size-4 text-muted" aria-hidden="true" />
        <h2 className="text-sm font-semibold text-foreground">Command vs Measurement</h2>
      </div>
      {anyCommanded ? (
        <CommandedTable motors={motors} />
      ) : (
        <p className="mt-4 rounded-xl border border-dashed border-border bg-surface-2/60 px-4 py-5 text-xs leading-relaxed text-muted">
          No safe commanded-position source is exposed in this milestone. Measured positions remain
          available in the joint table; target and error fields are not fabricated.
        </p>
      )}
    </section>
  );
}

function GripperCard({ telemetry }: { telemetry: RobotTelemetry | null }) {
  const j8 = telemetry?.motors[7];
  const fraction = telemetry?.gripper?.open_fraction;
  return (
    <section className="rounded-2xl border border-border bg-surface p-5">
      <div className="flex items-center gap-2.5">
        <Hand className="size-4 text-muted" aria-hidden="true" />
        <h2 className="text-sm font-semibold text-foreground">Gripper</h2>
      </div>
      <dl className="mt-4 space-y-3">
        {[
          ["Connection", j8 ? (j8.detected ? (j8.responding ? "Responding" : "Not responding") : "Not detected") : "Not checked"],
          ["Measured position", formatRad(j8?.position_rad)],
          ["Velocity", j8?.velocity_rad_s === null || j8?.velocity_rad_s === undefined ? "—" : `${j8.velocity_rad_s.toFixed(3)} rad/s`],
          ["Open fraction", fraction === null || fraction === undefined ? "Unavailable" : `${Math.round(fraction * 100)}%`],
          ["Fault", j8?.fault ?? "None reported"],
        ].map(([label, value]) => (
          <div key={label} className="flex items-baseline justify-between gap-4 border-b border-border/60 pb-2 last:border-0">
            <dt className="text-xs text-muted">{label}</dt>
            <dd className="text-right font-mono text-xs text-foreground">{value}</dd>
          </div>
        ))}
      </dl>
      {fraction === null || fraction === undefined ? (
        <p className="mt-3 text-[11px] leading-relaxed text-muted">
          Gripper percentage is shown only when the backend provides a real conversion; it is not inferred here.
        </p>
      ) : null}
    </section>
  );
}

function CameraCard({ telemetry }: { telemetry: RobotTelemetry | null }) {
  const right = telemetry?.cameras.find((camera) => camera.side === "right");
  const left = telemetry?.cameras.find((camera) => camera.side === "left");
  return (
    <section className="rounded-2xl border border-border bg-surface p-5">
      <div className="flex items-center gap-2.5">
        <Camera className="size-4 text-muted" aria-hidden="true" />
        <h2 className="text-sm font-semibold text-foreground">In-gripper Cameras</h2>
      </div>
      <div className="mt-4 space-y-3">
        {([
          ["Right Arducam B0495", right],
          ["Left Arducam B0495", left],
        ] as const).map(([label, camera]) => (
          <div key={label} className="rounded-xl border border-border bg-surface-2/60 px-3 py-3">
            <div className="flex items-center justify-between gap-3">
              <p className="text-sm font-medium text-foreground">{label}</p>
              <p className="text-xs text-muted">{cameraPresenceLabel(camera)}</p>
            </div>
            <dl className="mt-2 grid grid-cols-2 gap-2 text-xs">
              <div>
                <dt className="text-muted">Device</dt>
                <dd className="mt-0.5 break-all font-mono text-foreground">{camera?.device ?? "—"}</dd>
              </div>
              <div>
                <dt className="text-muted">Stream</dt>
                <dd className="mt-0.5 text-foreground">{cameraStreamLabel(camera)}</dd>
              </div>
              <div className="col-span-2">
                <dt className="text-muted">Last frame</dt>
                <dd className="mt-0.5 font-mono text-foreground">{formatMaybeTime(camera?.last_frame_at)}</dd>
              </div>
            </dl>
            {camera?.present && camera.streaming !== true && (
              <p className="mt-2 text-[11px] text-muted">Device detected, but no live frames are currently streaming.</p>
            )}
          </div>
        ))}
      </div>
    </section>
  );
}

function EventsAndDiagnostics({ events }: { events: ControlRobotEvent[] }) {
  const { diagnostics } = useHardware();
  const relevantChecks = diagnostics?.checks
    .filter((check) => check.status === "fail" || check.status === "unknown")
    .slice(0, 4) ?? [];
  const icons = {
    info: CircleCheck,
    warning: TriangleAlert,
    error: CircleAlert,
  };
  return (
    <section className="rounded-2xl border border-border bg-surface p-5">
      <div className="flex flex-wrap items-center justify-between gap-3">
        <div className="flex items-center gap-2.5">
          <ClipboardList className="size-4 text-muted" aria-hidden="true" />
          <h2 className="text-sm font-semibold text-foreground">Diagnostics & Event Log</h2>
        </div>
        <Link href="/dashboard" className="text-xs font-medium text-primary hover:text-teal-hover">
          Full hardware diagnostics
        </Link>
      </div>
      <div className="mt-4 grid gap-4 lg:grid-cols-2">
        <div>
          <h3 className="text-xs font-medium uppercase tracking-wide text-muted">Session events</h3>
          {events.length === 0 ? (
            <p className="mt-3 rounded-xl border border-dashed border-border bg-surface-2/60 px-4 py-5 text-xs text-muted">
              No robot telemetry transitions recorded in this browser session.
            </p>
          ) : (
            <ul className="mt-3 space-y-2">
              {events.map((event, index) => {
                const Icon = icons[event.severity];
                return (
                  <li key={`${event.key}-${event.at}-${index}`} className="flex gap-2.5 rounded-xl border border-border bg-surface-2/60 px-3 py-2">
                    <Icon className={`mt-0.5 size-3.5 ${event.severity === "error" ? "text-red-500" : event.severity === "warning" ? "text-gold" : "text-primary"}`} />
                    <div className="min-w-0 flex-1">
                      <p className="text-xs font-medium text-foreground">{event.message}</p>
                      <p className="mt-0.5 font-mono text-[10px] text-muted">{formatMaybeTime(event.at)}</p>
                    </div>
                  </li>
                );
              })}
            </ul>
          )}
        </div>
        <div>
          <h3 className="text-xs font-medium uppercase tracking-wide text-muted">Current diagnostic attention</h3>
          {relevantChecks.length === 0 ? (
            <p className="mt-3 rounded-xl border border-dashed border-border bg-surface-2/60 px-4 py-5 text-xs text-muted">
              No active diagnostic warnings or failures.
            </p>
          ) : (
            <ul className="mt-3 space-y-2">
              {relevantChecks.map((check) => (
                <li key={check.id} className="rounded-xl border border-border bg-surface-2/60 px-3 py-2">
                  <div className="flex items-center gap-2">
                    <CircleHelp className="size-3.5 text-gold" />
                    <p className="text-xs font-medium text-foreground">{check.label}</p>
                    <span className="font-mono text-[10px] uppercase text-muted">{check.status}</span>
                  </div>
                  <p className="mt-1 text-xs leading-relaxed text-muted">{check.message}</p>
                </li>
              ))}
            </ul>
          )}
        </div>
      </div>
    </section>
  );
}

function useOperatingMode() {
  const [status, setStatus] = useState<OperatingModeStatus | null>(null);
  const [error, setError] = useState<string | null>(null);
  useEffect(() => {
    let cancelled = false;
    const poll = async () => {
      try {
        const next = await fetchOperatingMode();
        if (!cancelled) {
          setStatus(next);
          setError(null);
        }
      } catch (err) {
        if (!cancelled) setError(err instanceof Error ? err.message : "operating mode unavailable");
      }
    };
    void poll();
    const timer = setInterval(() => void poll(), 1500);
    return () => {
      cancelled = true;
      clearInterval(timer);
    };
  }, []);
  return { status, error, setStatus };
}

function ModeSelector({ status, onSwitch, busy }: {
  status: OperatingModeStatus | null;
  onSwitch: (mode: OperatingMode) => void;
  busy: boolean;
}) {
  const active = status?.active_mode;
  return (
    <section className="rounded-2xl border-2 border-primary/50 bg-primary/5 p-5 shadow-[0_0_0_1px_rgba(20,184,166,0.08)]">
      <div className="flex flex-wrap items-center justify-between gap-4">
        <div className="flex items-center gap-3">
          <div className="flex size-10 items-center justify-center rounded-xl border border-primary/40 bg-primary/10">
            <Cpu className="size-5 text-primary" aria-hidden="true" />
          </div>
          <div>
            <p className="font-mono text-[10px] font-semibold uppercase tracking-[0.18em] text-primary">
              Robot source
            </p>
            <h2 className="mt-1 text-base font-semibold text-foreground">
              Choose Simulation or Physical OpenArm
            </h2>
            <p className="mt-0.5 text-xs text-muted">
              Active provider: {status?.provider ?? "checking"}{status?.switching ? " · switching" : ""}
            </p>
          </div>
        </div>
        <div className="grid min-w-full grid-cols-1 gap-2 rounded-xl border border-primary/30 bg-surface p-1.5 sm:min-w-[22rem] sm:grid-cols-2" role="group" aria-label="Robot source">
          {([
            ["mujoco", "Simulation", "MuJoCo physics"],
            ["hardware", "Physical OpenArm", "Measured CAN telemetry"],
          ] as const).map(([mode, labelText, description]) => (
            <button
              key={mode}
              type="button"
              disabled={busy || status?.switching}
              onClick={() => onSwitch(mode)}
              aria-pressed={active === mode}
              className={`rounded-lg px-5 py-3 text-left transition-colors disabled:opacity-50 ${
                active === mode
                  ? "bg-primary text-primary-foreground shadow-sm"
                  : "bg-surface-2 text-muted hover:bg-primary/10 hover:text-foreground"
              }`}
            >
              <span className="block text-sm font-semibold">{labelText}</span>
              <span className="mt-0.5 block text-[11px] opacity-80">{description}</span>
            </button>
          ))}
        </div>
      </div>
      <div className="mt-4 grid gap-3 sm:grid-cols-3">
        {[
          ["Simulation", status?.simulated && active === "mujoco" ? "Active" : "Available by switch"],
          ["Physical telemetry", active === "hardware" ? "Selected" : "Available by switch"],
          ["Physical control", status?.can_control_physical ? "Available" : "Unavailable"],
        ].map(([name, value]) => (
          <div key={name} className="rounded-xl border border-border bg-surface-2/60 px-3 py-2">
            <p className="text-xs text-muted">{name}</p>
            <p className="mt-1 text-sm font-medium text-foreground">{value}</p>
          </div>
        ))}
      </div>
    </section>
  );
}

function PhysicalControls({ status, busy, onStart, onStop, actionError }: {
  status: OperatingModeStatus | null;
  busy: boolean;
  onStart: () => void;
  onStop: () => void;
  actionError: string | null;
}) {
  const teleop = status?.teleoperation;
  return (
    <section className="rounded-2xl border border-border bg-surface p-5">
      <div className="flex flex-wrap items-center justify-between gap-3">
        <div>
          <h2 className="text-sm font-semibold text-foreground">Physical control</h2>
          <p className="mt-1 text-xs text-muted">{teleop?.reason ?? "Checking controller capability…"}</p>
        </div>
        <div className="flex gap-2">
          <button
            type="button"
            disabled={busy || !teleop?.available}
            onClick={onStart}
            className="inline-flex items-center gap-1.5 rounded-lg bg-primary px-3 py-1.5 text-xs font-semibold text-primary-foreground transition-opacity hover:opacity-90 disabled:opacity-50"
          >
            <Play className="size-3.5" aria-hidden="true" /> Start teleoperation
          </button>
          <button
            type="button"
            disabled={busy}
            onClick={onStop}
            className="inline-flex items-center gap-1.5 rounded-lg border border-border bg-surface-2 px-3 py-1.5 text-xs font-semibold text-foreground disabled:opacity-50"
          >
            <Square className="size-3.5" aria-hidden="true" /> Stop
          </button>
        </div>
      </div>
      <dl className="mt-4 grid gap-3 sm:grid-cols-3">
        {[
          ["State", teleop ? titleCase(teleop.state) : "Checking"],
          ["Leader data", formatMaybeTime(teleop?.leader_last_data_at)],
          ["Follower measured", formatMaybeTime(teleop?.follower_last_measured_at)],
        ].map(([name, value]) => (
          <div key={name} className="rounded-xl border border-border bg-surface-2/60 px-3 py-2">
            <dt className="text-xs text-muted">{name}</dt>
            <dd className="mt-1 text-sm font-medium text-foreground">{value}</dd>
          </div>
        ))}
      </dl>
      {teleop?.faults.length ? (
        <p className="mt-3 rounded-xl border border-red-500/40 bg-red-500/10 px-3 py-2 text-xs text-red-500">
          Motor faults: {teleop.faults.join(", ")}
        </p>
      ) : null}
      {actionError && (
        <p className="mt-3 rounded-xl border border-gold/50 bg-gold/10 px-3 py-2 text-xs text-gold">
          {actionError}
        </p>
      )}
      <p className="mt-4 text-[11px] leading-relaxed text-muted">
        The CAN observer is read-only. No joint sliders, torque commands, calibration or follower
        movement controls are exposed until a verified controller integration exists.
      </p>
    </section>
  );
}

export function ControlRobotDashboard() {
  const telemetryState = useTelemetry();
  const hardware = useHardware();
  const telemetry = telemetryState.telemetry;
  const operating = useOperatingMode();
  const [modeBusy, setModeBusy] = useState(false);
  const [modeError, setModeError] = useState<string | null>(null);
  const [teleopError, setTeleopError] = useState<string | null>(null);
  const activeMode = operating.status?.active_mode ?? telemetry?.mode ?? hardware.status?.mode ?? null;
  const visualizationSource = visualizationSourceForMode(activeMode);
  const driver = useMemo(
    () => (visualizationSource ? createTelemetryDriver(visualizationSource) : EMPTY_DRIVER),
    [visualizationSource],
  );

  const [events, setEvents] = useState<ControlRobotEvent[]>([]);
  const previousTelemetryRef = useRef<RobotTelemetry | null>(null);
  useEffect(() => {
    if (!telemetry) return;
    const additions = transitionEvents(previousTelemetryRef.current, telemetry);
    if (additions.length > 0) {
      setEvents((existing) => appendControlEvents(existing, additions, telemetry.captured_at));
    }
    previousTelemetryRef.current = telemetry;
  }, [telemetry]);

  const switchMode = async (mode: OperatingMode) => {
    setModeBusy(true);
    setModeError(null);
    try {
      const response = await switchOperatingMode(mode);
      operating.setStatus(response.status);
    } catch (err) {
      setModeError(err instanceof Error ? err.message : "mode switch failed");
    } finally {
      setModeBusy(false);
    }
  };

  const teleoperationAction = async (action: "start" | "stop") => {
    setModeBusy(true);
    setTeleopError(null);
    try {
      if (action === "start") {
        await requestTeleoperationStart();
      } else {
        const response = await requestTeleoperationStop();
        operating.setStatus((current) => current && {
          ...current,
          teleoperation: response.status,
        });
      }
    } catch (err) {
      setTeleopError(err instanceof Error ? err.message : "teleoperation request failed");
    } finally {
      setModeBusy(false);
    }
  };

  const connected = viewportConnected(telemetry);
  const stale = telemetry?.measurement_state === "stale";
  const viewportMessage = viewportStatusMessage(telemetry);

  return (
    <div className="flex flex-col gap-6">
      <p className="-mt-2 text-sm text-muted">
        Select the actual backend provider. Physical mode remains read-only until a verified
        follower controller is available; simulated commands never reach CAN.
      </p>

      <ModeSelector status={operating.status} busy={modeBusy} onSwitch={(mode) => void switchMode(mode)} />
      {(modeError || operating.error) && (
        <p className="rounded-xl border border-red-500/40 bg-red-500/10 px-4 py-3 text-sm text-red-500">
          {modeError ?? operating.error}
        </p>
      )}

      <div className="grid gap-6 xl:grid-cols-3">
        <div className="xl:col-span-2">
          <OpenArmViewport
            driver={driver}
            source={visualizationSource ?? "unknown"}
            connected={connected}
            stale={stale}
            statusMessage={viewportMessage}
            label={
              visualizationSource === "simulation"
                ? "OpenArm 2.0 · simulation"
                : visualizationSource === "hardware"
                  ? "OpenArm 2.0 · physical follower"
                  : "OpenArm 2.0 · source unavailable"
            }
          />
        </div>
        <StatusCard telemetry={telemetry} />
      </div>

      {!telemetryState.online && !telemetry && (
        <div className="rounded-xl border border-dashed border-border bg-surface-2/60 px-4 py-3 text-sm text-muted">
          {telemetryState.error ?? "Waiting for Mirality Core telemetry…"}
        </div>
      )}

      {activeMode === "mujoco" ? (
        <SimPanel />
      ) : activeMode === "hardware" ? (
        <PhysicalControls
          status={operating.status}
          busy={modeBusy}
          actionError={teleopError}
          onStart={() => void teleoperationAction("start")}
          onStop={() => void teleoperationAction("stop")}
        />
      ) : null}

      <JointTelemetry />

      <div className="grid gap-6 xl:grid-cols-3">
        <CommandMeasurementCard telemetry={telemetry} />
        <GripperCard telemetry={telemetry} />
        <CameraCard telemetry={telemetry} />
      </div>

      <EventsAndDiagnostics events={events} />

      <div className="rounded-xl border border-border bg-surface-2/50 px-4 py-3 text-xs leading-relaxed text-muted">
        <Network className="mr-1.5 inline size-3.5" aria-hidden="true" />
        KER remains a separate leader subsystem. This page only reports its presence in telemetry;
        it never uses KER encoder values as physical follower measurements and never starts streaming.
      </div>
    </div>
  );
}
