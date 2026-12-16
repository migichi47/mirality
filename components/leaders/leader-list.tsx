"use client";

/**
 * Known leader devices. The KER is listed read-only — it is managed by its
 * own API and the controls on the dashboard, not by this page.
 */

import { useLeaders } from "@/components/leaders/use-leaders";
import type { LeaderInfo } from "@/lib/mirality-api";
import { Watch } from "lucide-react";

function formatTime(iso: string | null): string {
  if (!iso) return "—";
  const date = new Date(iso);
  return Number.isNaN(date.getTime()) ? "—" : date.toLocaleString();
}

function LeaderRow({ leader }: { leader: LeaderInfo }) {
  const connected = leader.connection === "connected";

  return (
    <li className="flex flex-wrap items-center justify-between gap-3 rounded-xl border border-border bg-surface-2/60 px-4 py-3">
      <div className="flex min-w-0 items-center gap-3">
        <span
          className={`size-2 shrink-0 rounded-full ${connected ? "bg-primary" : "bg-muted"}`}
          aria-hidden="true"
        />
        <Watch className="size-4 shrink-0 text-muted" aria-hidden="true" />
        <div className="min-w-0">
          <p className="truncate text-sm font-medium text-foreground">
            {leader.label}
            {leader.owns_target && (
              <span className="ml-2 rounded border border-primary/50 bg-primary/10 px-1 font-mono text-[10px] font-semibold leading-4 text-foreground">
                CONTROLLING
              </span>
            )}
          </p>
          <p className="font-mono text-[11px] text-muted">
            {connected ? "connected" : "offline"}
            {leader.streaming ? " · streaming" : ""}
            {leader.last_seen_at ? ` · seen ${formatTime(leader.last_seen_at)}` : ""}
          </p>
        </div>
      </div>
    </li>
  );
}

export function LeaderList() {
  const { leaders, error } = useLeaders();

  return (
    <section className="rounded-2xl border border-border bg-surface p-5">
      <h2 className="text-sm font-semibold text-foreground">Leader devices</h2>
      {error && (
        <p className="mt-3 rounded-xl border border-red-500/40 bg-red-500/10 px-3 py-2 font-mono text-[11px] text-red-500">
          {error}
        </p>
      )}
      {leaders.length === 0 ? (
        <p className="mt-4 rounded-xl border border-dashed border-border bg-surface-2/60 px-4 py-6 text-center text-xs text-muted">
          No KER leader state is available yet.
        </p>
      ) : (
        <ul className="mt-4 space-y-2">
          {leaders.map((leader) => (
            <LeaderRow key={leader.id} leader={leader} />
          ))}
        </ul>
      )}
    </section>
  );
}
