"use client";

/**
 * Known leader devices: paired phones (connect state, target ownership,
 * disconnect/unpair) and the KER, which is listed read-only — it is managed
 * by its own API, not by this page.
 */

import { useLeaders } from "@/components/leaders/use-leaders";
import { disconnectLeader, revokeLeader } from "@/lib/leader-store";
import type { LeaderInfo } from "@/lib/mirality-api";
import { Smartphone, Watch } from "lucide-react";

function formatTime(iso: string | null): string {
  if (!iso) return "—";
  const date = new Date(iso);
  return Number.isNaN(date.getTime()) ? "—" : date.toLocaleString();
}

function LeaderRow({ leader, busy }: { leader: LeaderInfo; busy: boolean }) {
  const connected = leader.connection === "connected";
  const isPhone = leader.kind === "phone";

  return (
    <li className="flex flex-wrap items-center justify-between gap-3 rounded-xl border border-border bg-surface-2/60 px-4 py-3">
      <div className="flex min-w-0 items-center gap-3">
        <span
          className={`size-2 shrink-0 rounded-full ${connected ? "bg-primary" : "bg-muted"}`}
          aria-hidden="true"
        />
        {isPhone ? (
          <Smartphone className="size-4 shrink-0 text-muted" aria-hidden="true" />
        ) : (
          <Watch className="size-4 shrink-0 text-muted" aria-hidden="true" />
        )}
        <div className="min-w-0">
          <p className="truncate text-sm font-medium text-foreground">
            {leader.label}
            {leader.owns_target && (
              <span className="ml-2 rounded border border-primary/50 bg-primary/10 px-1 font-mono text-[10px] font-semibold leading-4 text-foreground">
                CONTROLLING
              </span>
            )}
            {leader.revoked && (
              <span className="ml-2 rounded border border-red-500/50 px-1 font-mono text-[10px] font-semibold leading-4 text-red-500">
                REVOKED
              </span>
            )}
          </p>
          <p className="font-mono text-[11px] text-muted">
            {connected ? "connected" : "offline"}
            {leader.streaming ? " · streaming" : ""} · paired {formatTime(leader.paired_at)}
            {leader.last_seen_at ? ` · seen ${formatTime(leader.last_seen_at)}` : ""}
          </p>
        </div>
      </div>

      {isPhone && !leader.revoked && (
        <div className="flex shrink-0 gap-2">
          {connected && (
            <button
              type="button"
              disabled={busy}
              onClick={() => void disconnectLeader(leader.id)}
              className="rounded-lg border border-border bg-surface px-2.5 py-1 text-xs font-semibold text-foreground transition-colors hover:bg-surface-2 disabled:opacity-50"
            >
              Disconnect
            </button>
          )}
          <button
            type="button"
            disabled={busy}
            onClick={() => void revokeLeader(leader.id)}
            className="rounded-lg border border-red-500/50 bg-red-500/10 px-2.5 py-1 text-xs font-semibold text-red-500 transition-colors hover:bg-red-500/20 disabled:opacity-50"
          >
            Unpair
          </button>
        </div>
      )}
    </li>
  );
}

export function LeaderList() {
  const { leaders, busy, error } = useLeaders();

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
          No leader devices are known yet. Pair a phone to get started.
        </p>
      ) : (
        <ul className="mt-4 space-y-2">
          {leaders.map((leader) => (
            <LeaderRow key={leader.id} leader={leader} busy={busy} />
          ))}
        </ul>
      )}
    </section>
  );
}
