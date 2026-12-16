"use client";

import { useDeviceReadiness } from "@/components/devices/use-device-readiness";
import { OpenArmViewport } from "@/components/robot/openarm-viewport";
import { useTelemetry } from "@/components/simulation/use-simulation";
import {
  formatMaybeTime,
  measurementStateLabel,
} from "@/lib/control-robot";
import {
  refreshDeviceReadiness,
  type CheckReport,
  type DeviceCategory,
  type DeviceReadiness,
  type DeviceReadinessState,
} from "@/lib/mirality-api";
import { createTelemetryDriver, type RobotViewportDriver } from "@/lib/robot-visualization";
import {
  Cable,
  Camera,
  CircleAlert,
  CircleCheck,
  CircleHelp,
  Hand,
  RefreshCw,
  Settings,
  Usb,
} from "lucide-react";
import Link from "next/link";
import { useMemo, useState } from "react";

const EMPTY_DRIVER: RobotViewportDriver = {
  read: () => null,
  subscribe: () => () => {},
};

const STATE_STYLE: Record<DeviceReadinessState, string> = {
  ready: "border-primary/50 bg-primary/10 text-primary",
  connected: "border-primary/40 bg-primary/5 text-foreground",
  connecting: "border-gold/50 bg-gold/10 text-gold",
  stale: "border-gold/50 bg-gold/10 text-gold",
  not_checked: "border-border bg-surface-2 text-muted",
  not_detected: "border-border bg-surface-2 text-muted",
  unavailable: "border-border bg-surface-2 text-muted",
  error: "border-red-500/40 bg-red-500/10 text-red-500",
};

function label(value: string): string {
  return value.replaceAll("_", " ").replace(/\b\w/g, (char) => char.toUpperCase());
}

function StatePill({ state }: { state: DeviceReadinessState }) {
  return (
    <span className={`rounded-full border px-2 py-0.5 text-[11px] font-semibold ${STATE_STYLE[state]}`}>
      {label(state)}
    </span>
  );
}

function CheckList({ checks }: { checks: CheckReport[] }) {
  return (
    <ul className="mt-3 space-y-2">
      {checks.map((check) => {
        const Icon = check.status === "pass" ? CircleCheck : check.status === "fail" ? CircleAlert : CircleHelp;
        return (
          <li key={check.id} className="rounded-lg border border-border/70 bg-surface-2/50 px-3 py-2">
            <div className="flex items-center gap-2">
              <Icon className={`size-3.5 ${check.status === "pass" ? "text-primary" : check.status === "fail" ? "text-red-500" : "text-gold"}`} />
              <p className="text-xs font-medium text-foreground">{check.label}</p>
              <span className="ml-auto font-mono text-[10px] uppercase text-muted">{check.status}</span>
            </div>
            <p className="mt-1 text-xs leading-relaxed text-muted">{check.message}</p>
            {(check.error || check.hint) && (
              <p className="mt-1 text-[11px] leading-relaxed text-muted">
                {check.error ? `Error: ${check.error}` : check.hint}
              </p>
            )}
          </li>
        );
      })}
    </ul>
  );
}

function CategoryCard({ category }: { category: DeviceCategory }) {
  const icons = {
    ker: Usb,
    follower: Hand,
    can: Cable,
    cameras: Camera,
    controller: Settings,
  };
  const Icon = icons[category.id as keyof typeof icons] ?? Settings;
  return (
    <section className="rounded-2xl border border-border bg-surface p-5">
      <div className="flex items-start justify-between gap-3">
        <div className="flex items-center gap-2.5">
          <Icon className="size-4 text-muted" aria-hidden="true" />
          <div>
            <h2 className="text-sm font-semibold text-foreground">{category.label}</h2>
            <p className="mt-0.5 text-[11px] uppercase tracking-wide text-muted">
              {category.required ? "Required" : "Optional"}
            </p>
          </div>
        </div>
        <StatePill state={category.state} />
      </div>
      <p className="mt-4 text-sm leading-relaxed text-muted">{category.message}</p>
      {category.hint && (
        <p className="mt-2 rounded-lg border border-border bg-surface-2/60 px-3 py-2 text-xs leading-relaxed text-muted">
          {category.hint}
        </p>
      )}
      <CheckList checks={category.checks} />
    </section>
  );
}

function Summary({ readiness, busy, onRefresh }: {
  readiness: DeviceReadiness | null;
  busy: boolean;
  onRefresh: () => void;
}) {
  const presentCameras = readiness?.camera_devices.filter((camera) => camera.configured && camera.present).length ?? 0;
  const configuredCameras = readiness?.camera_devices.filter((camera) => camera.configured).length ?? 0;
  return (
    <section className="rounded-2xl border border-border bg-surface p-5">
      <div className="flex flex-wrap items-center justify-between gap-3">
        <div>
          <h2 className="text-sm font-semibold text-foreground">Workstation readiness</h2>
          <p className="mt-1 text-xs text-muted">
            Central backend checks · updated {formatMaybeTime(readiness?.updated_at)}
          </p>
        </div>
        <div className="flex items-center gap-2">
          <span className={`rounded-full border px-2.5 py-1 text-xs font-semibold ${
            readiness?.overall_state === "ready"
              ? "border-primary/50 bg-primary/10 text-primary"
              : readiness?.overall_state === "partially_ready"
                ? "border-gold/50 bg-gold/10 text-gold"
                : "border-border bg-surface-2 text-muted"
          }`}>
            {readiness ? label(readiness.overall_state) : "Checking"}
          </span>
          <button
            type="button"
            onClick={onRefresh}
            disabled={busy}
            className="inline-flex items-center gap-1.5 rounded-lg bg-primary px-3 py-1.5 text-xs font-semibold text-primary-foreground transition-opacity hover:opacity-90 disabled:opacity-50"
          >
            <RefreshCw className={`size-3.5 ${busy ? "animate-spin" : ""}`} aria-hidden="true" />
            Recheck devices
          </button>
        </div>
      </div>
      <dl className="mt-4 grid gap-3 sm:grid-cols-2 xl:grid-cols-5">
        {[
          ["KER Leader", readiness?.ker.state],
          ["OpenArm Follower", readiness?.follower.state],
          ["CAN-FD", readiness?.can.state],
          ["Cameras", readiness?.cameras.state],
          ["Controller", readiness?.controller.state],
        ].map(([name, state]) => (
          <div key={name} className="rounded-xl border border-border bg-surface-2/60 px-3 py-2">
            <dt className="text-xs text-muted">{name}</dt>
            <dd className="mt-1 text-sm font-medium text-foreground">{state ? label(state) : "Checking"}</dd>
          </div>
        ))}
      </dl>
      <p className="mt-3 text-xs text-muted">
        Cameras: {presentCameras}/{configuredCameras} configured devices detected. Physical teleoperation:
        {readiness ? ` ${label(readiness.teleoperation)}.` : " checking."} Recording:
        {readiness ? ` ${label(readiness.recording)}.` : " checking."}
      </p>
    </section>
  );
}

function CameraInventory({ readiness }: { readiness: DeviceReadiness | null }) {
  const cameras = readiness?.camera_devices ?? [];
  return (
    <section className="rounded-2xl border border-border bg-surface p-5">
      <div className="flex items-center gap-2.5">
        <Camera className="size-4 text-muted" aria-hidden="true" />
        <h2 className="text-sm font-semibold text-foreground">Camera discovery</h2>
      </div>
      {cameras.length === 0 ? (
        <p className="mt-4 rounded-xl border border-dashed border-border bg-surface-2/60 px-4 py-5 text-xs text-muted">
          No cameras have been discovered by the backend.
        </p>
      ) : (
        <div className="mt-4 grid gap-3 md:grid-cols-2">
          {cameras.map((camera) => (
            <article key={camera.id} className="rounded-xl border border-border bg-surface-2/60 p-3">
              <div className="flex items-start justify-between gap-3">
                <div>
                  <h3 className="text-sm font-medium text-foreground">{camera.name}</h3>
                  <p className="mt-0.5 font-mono text-[11px] text-muted">{camera.role} · {camera.id}</p>
                </div>
                <span className="rounded-full border border-border px-2 py-0.5 text-[11px] text-muted">
                  {label(camera.state)}
                </span>
              </div>
              <dl className="mt-3 grid grid-cols-2 gap-2 text-xs">
                <div><dt className="text-muted">Device</dt><dd className="break-all font-mono">{camera.device_path ?? "—"}</dd></div>
                <div><dt className="text-muted">Stable ID</dt><dd className="break-all font-mono">{camera.stable_id ?? "—"}</dd></div>
                <div><dt className="text-muted">Resolution</dt><dd>{camera.width && camera.height ? `${camera.width}×${camera.height}` : "—"}</dd></div>
                <div><dt className="text-muted">FPS</dt><dd>{camera.fps?.toFixed(1) ?? "—"}</dd></div>
              </dl>
              {camera.error && <p className="mt-2 text-xs text-red-500">{camera.error}</p>}
            </article>
          ))}
        </div>
      )}
    </section>
  );
}

export function DeviceSetupDashboard() {
  const { online, readiness, error } = useDeviceReadiness();
  const { telemetry } = useTelemetry();
  const [busy, setBusy] = useState(false);
  const [actionError, setActionError] = useState<string | null>(null);

  const physicalMeasured = telemetry?.source === "physical" &&
    (telemetry.measurement_state === "available" || telemetry.measurement_state === "stale");
  const driver = useMemo(
    () => (physicalMeasured ? createTelemetryDriver("hardware") : EMPTY_DRIVER),
    [physicalMeasured],
  );

  const refresh = async () => {
    setBusy(true);
    setActionError(null);
    try {
      await refreshDeviceReadiness();
    } catch (err) {
      setActionError(err instanceof Error ? err.message : "device refresh failed");
    } finally {
      setBusy(false);
    }
  };

  const viewportMessage = physicalMeasured
    ? telemetry?.measurement_state === "stale"
      ? "Physical measurements are stale — preserving the last measured pose"
      : null
    : "Physical measurements unavailable — neutral reference pose, not live telemetry";

  return (
    <div className="flex flex-col gap-6">
      <p className="-mt-2 text-sm text-muted">
        Authoritative backend readiness for the leader, follower, CAN-FD bus, cameras and controller.
      </p>

      <Summary readiness={readiness} busy={busy} onRefresh={() => void refresh()} />
      {(actionError || (!online && error)) && (
        <p className="rounded-xl border border-red-500/40 bg-red-500/10 px-4 py-3 text-sm text-red-500">
          {actionError ?? error}
        </p>
      )}

      <div className="grid gap-6 xl:grid-cols-3">
        <div className="xl:col-span-2">
          <OpenArmViewport
            driver={driver}
            source={physicalMeasured ? "hardware" : "unknown"}
            connected={Boolean(physicalMeasured)}
            stale={telemetry?.measurement_state === "stale"}
            statusMessage={viewportMessage}
            label={physicalMeasured ? "OpenArm follower · measured pose" : "OpenArm 2.0 · neutral reference"}
          />
          <p className="mt-3 rounded-xl border border-border bg-surface-2/50 px-4 py-3 text-xs leading-relaxed text-muted">
            The model follows measured J1–J8 positions only. KER is not required for physical
            observation; physical teleoperation remains unavailable until a verified controller owns the follower.
          </p>
        </div>
        <section className="rounded-2xl border border-border bg-surface p-5">
          <h2 className="text-sm font-semibold text-foreground">Physical observation</h2>
          <dl className="mt-4 space-y-3 text-sm">
            {[
              ["Provider", readiness?.provider ?? telemetry?.provider ?? "—"],
              ["Robot source", telemetry?.source ?? "unavailable"],
              ["Connection", telemetry ? label(telemetry.connection) : "unknown"],
              ["Measurement", measurementStateLabel(telemetry)],
              ["Last measured", formatMaybeTime(telemetry?.last_measured_at)],
              ["Teleoperation", readiness ? label(readiness.teleoperation) : "checking"],
            ].map(([name, value]) => (
              <div key={name} className="flex justify-between gap-4 border-b border-border/60 pb-2 last:border-0">
                <dt className="text-muted">{name}</dt><dd className="text-right font-medium text-foreground">{value}</dd>
              </div>
            ))}
          </dl>
          <Link href="/calibration" className="mt-4 inline-flex text-xs font-medium text-primary hover:text-teal-hover">
            Open calibration workflow
          </Link>
        </section>
      </div>

      <div className="grid gap-6 xl:grid-cols-2">
        {readiness && [readiness.ker, readiness.follower, readiness.can, readiness.controller].map((category) => (
          <CategoryCard key={category.id} category={category} />
        ))}
      </div>
      <CameraInventory readiness={readiness} />
    </div>
  );
}
