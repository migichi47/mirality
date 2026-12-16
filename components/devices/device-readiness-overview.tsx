"use client";

import { useDeviceReadiness } from "@/components/devices/use-device-readiness";
import type { DeviceReadinessState } from "@/lib/mirality-api";
import Link from "next/link";

function label(value: string): string {
  return value.replaceAll("_", " ").replace(/\b\w/g, (char) => char.toUpperCase());
}

function stateClass(state: DeviceReadinessState): string {
  if (state === "ready") return "bg-primary";
  if (state === "connected" || state === "connecting" || state === "stale") return "bg-gold";
  if (state === "error") return "bg-red-500";
  return "bg-muted";
}

export function DeviceReadinessOverview() {
  const { online, readiness, error } = useDeviceReadiness();
  return (
    <section className="rounded-2xl border border-border bg-surface p-5">
      <div className="flex flex-wrap items-center justify-between gap-3">
        <div>
          <h2 className="text-sm font-semibold text-foreground">Device readiness</h2>
          <p className="mt-1 text-xs text-muted">
            {readiness ? label(readiness.overall_state) : online ? "Checking" : "Backend unavailable"}
          </p>
        </div>
        <Link href="/device-setup" className="text-xs font-medium text-primary hover:text-teal-hover">
          Device Setup
        </Link>
      </div>
      {error && !readiness ? (
        <p className="mt-4 rounded-xl border border-red-500/40 bg-red-500/10 px-3 py-2 text-xs text-red-500">{error}</p>
      ) : (
        <dl className="mt-4 grid gap-3 sm:grid-cols-2 xl:grid-cols-5">
          {([
            ["KER", readiness?.ker.state],
            ["Follower", readiness?.follower.state],
            ["CAN-FD", readiness?.can.state],
            ["Cameras", readiness?.cameras.state],
            ["Teleoperation", readiness?.teleoperation],
          ] as [string, DeviceReadinessState | undefined][]).map(([name, state]) => (
            <div key={name} className="rounded-xl border border-border bg-surface-2/60 px-3 py-2">
              <dt className="flex items-center gap-2 text-xs text-muted">
                <span className={`size-2 rounded-full ${state ? stateClass(state) : "bg-muted"}`} />
                {name}
              </dt>
              <dd className="mt-1 text-sm font-medium text-foreground">{state ? label(state) : "Checking"}</dd>
            </div>
          ))}
        </dl>
      )}
    </section>
  );
}
