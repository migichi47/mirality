"use client";

/**
 * Simulation controls: engine lifecycle, predefined actions, joint targets
 * (limit-enforced), gripper. Every command goes to the simulation provider
 * only — the backend rejects them in any other mode.
 */

import { useSimulation, useTelemetry } from "@/components/simulation/use-simulation";
import { simAction, simCommand, simGripper, simTargets } from "@/lib/simulation-store";
import type { SimEngineState } from "@/lib/mirality-api";
import {
  ArrowUpFromLine,
  Hand,
  Home,
  Pause,
  Play,
  RotateCcw,
  Square,
} from "lucide-react";
import { useRef, useState } from "react";

const STATE_CONFIG: Record<SimEngineState, { label: string; dotClass: string }> = {
  running: { label: "Running", dotClass: "bg-primary" },
  paused: { label: "Paused", dotClass: "bg-gold" },
  initializing: { label: "Starting", dotClass: "bg-gold animate-pulse" },
  stopped: { label: "Stopped", dotClass: "bg-muted" },
  fault: { label: "Fault", dotClass: "bg-red-500" },
};

function format(value: number | null | undefined, digits = 2): string {
  return value === null || value === undefined ? "—" : value.toFixed(digits);
}

function JointSliders() {
  const { status, busy } = useSimulation();
  const { telemetry } = useTelemetry();
  const timers = useRef<Record<number, ReturnType<typeof setTimeout>>>({});
  const [draft, setDraft] = useState<Record<number, number>>({});

  if (!status || status.limits.length === 0) {
    return null;
  }

  const send = (index: number, value: number) => {
    const current = status.targets ?? telemetry?.motors.map((m) => m.position_rad ?? 0) ?? [];
    if (current.length !== 8) return;
    const targets = [...current];
    targets[index] = value;
    clearTimeout(timers.current[index]);
    timers.current[index] = setTimeout(() => void simTargets(targets), 120);
  };

  return (
    <div className="space-y-3">
      {status.limits.map((limit, index) => {
        const position = telemetry?.motors[index]?.position_rad;
        const value = draft[index] ?? position ?? status.targets?.[index] ?? 0;
        return (
          <div key={limit.joint}>
            <div className="flex items-baseline justify-between">
              <label
                htmlFor={`joint-${index}`}
                className="text-xs font-medium text-foreground"
              >
                {limit.joint}
                {index === 7 && <span className="ml-1 text-muted">gripper</span>}
              </label>
              <span className="font-mono text-[11px] text-muted">
                {format(position)} rad → {format(value)}
              </span>
            </div>
            <input
              id={`joint-${index}`}
              type="range"
              min={limit.min}
              max={limit.max}
              step={(limit.max - limit.min) / 200}
              value={value}
              disabled={busy || status.state === "fault"}
              onChange={(event) => {
                const next = Number(event.target.value);
                setDraft((d) => ({ ...d, [index]: next }));
                send(index, next);
              }}
              onPointerUp={() =>
                setDraft((d) => {
                  const next = { ...d };
                  delete next[index];
                  return next;
                })
              }
              className="mt-1 w-full accent-[var(--color-primary)]"
            />
          </div>
        );
      })}
    </div>
  );
}

export function SimPanel() {
  const { available, status, busy, error } = useSimulation();

  if (!available || !status) {
    return (
      <section className="rounded-2xl border border-border bg-surface p-5">
        <h2 className="text-sm font-semibold text-foreground">Simulation</h2>
        <div className="mt-4 rounded-xl border border-dashed border-border bg-surface-2/60 px-4 py-6">
          <p className="text-center text-xs leading-relaxed text-muted">
            The MuJoCo simulation is not active.
            {error ? ` (${error})` : ""}
            <br />
            Start the backend with{" "}
            <code className="font-mono text-foreground">MIRALITY_MODE=mujoco</code>:
          </p>
          <p className="mt-3 break-all text-center font-mono text-[11px] leading-relaxed text-foreground">
            cd backend &amp;&amp; wsl -d Ubuntu-22.04 -- bash -lc
            &quot;MIRALITY_MODE=mujoco ./run.sh serve&quot;
          </p>
        </div>
      </section>
    );
  }

  const config = STATE_CONFIG[status.state];

  return (
    <section className="flex flex-col gap-5 rounded-2xl border border-border bg-surface p-5">
      <div className="flex flex-wrap items-center justify-between gap-3">
        <h2 className="text-sm font-semibold text-foreground">Simulation</h2>
        <div className="flex items-center gap-2">
          <span className="inline-flex items-center gap-1.5 rounded-full border border-border bg-surface-2 px-2 py-0.5 text-xs font-medium">
            <span className={`size-2 rounded-full ${config.dotClass}`} aria-hidden="true" />
            {config.label}
          </span>
          <span className="rounded border border-gold/50 px-1 font-mono text-[10px] font-semibold leading-4 text-foreground">
            SIMULATED
          </span>
        </div>
      </div>

      {status.error && (
        <p className="rounded-xl border border-red-500/40 bg-red-500/10 px-3 py-2 font-mono text-[11px] text-red-500">
          {status.error}
        </p>
      )}

      <dl className="grid grid-cols-3 gap-2 text-center">
        {[
          ["Model", status.model ?? "—"],
          ["Scene", status.scene ?? "—"],
          ["Arm", status.arm ?? "—"],
          ["Sim time", `${format(status.sim_time_s, 1)} s`],
          ["Physics", status.physics_hz ? `${status.physics_hz} Hz` : "—"],
          ["Contacts", format(status.contacts, 0)],
        ].map(([label, value]) => (
          <div key={label} className="rounded-lg border border-border bg-surface-2/60 px-2 py-1.5">
            <dt className="text-[10px] uppercase tracking-wide text-muted">{label}</dt>
            <dd className="text-xs font-medium text-foreground">{value.slice(0, 10)}</dd>
          </div>
        ))}
      </dl>

      <div className="flex flex-wrap gap-2" role="group" aria-label="Simulation controls">
        {status.state === "paused" || status.state === "stopped" ? (
          <button
            type="button"
            disabled={busy}
            onClick={() => void simCommand("resume")}
            className="inline-flex items-center gap-1.5 rounded-lg bg-primary px-3 py-1.5 text-xs font-semibold text-primary-foreground transition-opacity hover:opacity-90 disabled:opacity-50"
          >
            <Play className="size-3.5" aria-hidden="true" /> Resume
          </button>
        ) : (
          <button
            type="button"
            disabled={busy}
            onClick={() => void simCommand("pause")}
            className="inline-flex items-center gap-1.5 rounded-lg bg-primary px-3 py-1.5 text-xs font-semibold text-primary-foreground transition-opacity hover:opacity-90 disabled:opacity-50"
          >
            <Pause className="size-3.5" aria-hidden="true" /> Pause
          </button>
        )}
        <button
          type="button"
          disabled={busy}
          onClick={() => void simCommand("reset")}
          className="inline-flex items-center gap-1.5 rounded-lg border border-border bg-surface-2 px-3 py-1.5 text-xs font-semibold text-foreground transition-colors hover:bg-surface disabled:opacity-50"
        >
          <RotateCcw className="size-3.5" aria-hidden="true" /> Reset
        </button>
        <button
          type="button"
          disabled={busy}
          onClick={() => void simCommand("stop")}
          className="inline-flex items-center gap-1.5 rounded-lg border border-red-500/50 bg-red-500/10 px-3 py-1.5 text-xs font-semibold text-red-500 transition-colors hover:bg-red-500/20 disabled:opacity-50"
        >
          <Square className="size-3.5" aria-hidden="true" /> Stop motion
        </button>
      </div>

      <div className="flex flex-wrap gap-2" role="group" aria-label="Movement actions">
        <button
          type="button"
          disabled={busy || status.state !== "running"}
          onClick={() => void simAction("lift")}
          className="inline-flex items-center gap-1.5 rounded-lg border border-border bg-surface-2 px-3 py-1.5 text-xs font-semibold text-foreground transition-colors hover:bg-surface disabled:opacity-50"
        >
          <ArrowUpFromLine className="size-3.5" aria-hidden="true" /> Lift arm
        </button>
        <button
          type="button"
          disabled={busy || status.state !== "running"}
          onClick={() => void simAction("home")}
          className="inline-flex items-center gap-1.5 rounded-lg border border-border bg-surface-2 px-3 py-1.5 text-xs font-semibold text-foreground transition-colors hover:bg-surface disabled:opacity-50"
        >
          <Home className="size-3.5" aria-hidden="true" /> Home
        </button>
        <button
          type="button"
          disabled={busy || status.state !== "running"}
          onClick={() => void simGripper({ action: "open" })}
          className="inline-flex items-center gap-1.5 rounded-lg border border-border bg-surface-2 px-3 py-1.5 text-xs font-semibold text-foreground transition-colors hover:bg-surface disabled:opacity-50"
        >
          <Hand className="size-3.5" aria-hidden="true" /> Open gripper
        </button>
        <button
          type="button"
          disabled={busy || status.state !== "running"}
          onClick={() => void simGripper({ action: "close" })}
          className="inline-flex items-center gap-1.5 rounded-lg border border-border bg-surface-2 px-3 py-1.5 text-xs font-semibold text-foreground transition-colors hover:bg-surface disabled:opacity-50"
        >
          <Hand className="size-3.5 rotate-90" aria-hidden="true" /> Close gripper
        </button>
      </div>

      <div className="border-t border-border pt-4">
        <h3 className="mb-3 text-xs font-semibold uppercase tracking-wide text-muted">
          Joint targets (rad)
        </h3>
        <JointSliders />
      </div>
    </section>
  );
}
