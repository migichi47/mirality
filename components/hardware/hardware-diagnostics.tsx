"use client";

import { useHardware } from "@/components/hardware/use-hardware";
import { recheckHardware } from "@/lib/hardware-store";
import { API_BASE_URL, type CheckReport, type CheckStatus } from "@/lib/mirality-api";
import { HeartPulse, RefreshCw } from "lucide-react";

const STATUS_CONFIG: Record<CheckStatus, { label: string; dotClass: string }> = {
  pass: { label: "OK", dotClass: "bg-primary" },
  fail: { label: "Failed", dotClass: "bg-red-500" },
  unknown: { label: "Unknown", dotClass: "bg-gold" },
  skipped: { label: "Skipped", dotClass: "bg-muted" },
  pending: { label: "Pending", dotClass: "bg-gold animate-pulse" },
};

function formatTime(value: string | null): string {
  return value ? new Date(value).toLocaleTimeString() : "never";
}

function CheckRow({ check }: { check: CheckReport }) {
  const config = STATUS_CONFIG[check.status];
  return (
    <li className="flex gap-3 px-4 py-3">
      <span
        className={`mt-1.5 size-2 shrink-0 rounded-full ${config.dotClass}`}
        aria-hidden="true"
      />
      <div className="min-w-0 flex-1">
        <div className="flex flex-wrap items-baseline justify-between gap-x-4 gap-y-1">
          <p className="text-sm font-medium text-foreground">
            {check.label}
            <span className="ml-2 text-xs font-normal text-muted">{config.label}</span>
          </p>
          <p className="font-mono text-[11px] text-muted">
            last OK {formatTime(check.last_success_at)}
          </p>
        </div>
        <p className="mt-0.5 text-xs leading-relaxed text-muted">{check.message}</p>
        {check.error && (
          <p className="mt-1 whitespace-pre-wrap break-words font-mono text-[11px] text-red-500">
            {check.error}
          </p>
        )}
        {check.hint && (
          <p className="mt-1 text-xs leading-relaxed text-foreground">{check.hint}</p>
        )}
      </div>
    </li>
  );
}

function Notice({ children }: { children: React.ReactNode }) {
  return (
    <div className="mt-4 flex min-h-24 items-center justify-center rounded-xl border border-dashed border-border bg-surface-2/60 px-4 py-6">
      <p className="text-center text-xs leading-relaxed text-muted">{children}</p>
    </div>
  );
}

export function HardwareDiagnostics() {
  const { backend, diagnostics, error, refreshing } = useHardware();

  return (
    <section className="rounded-2xl border border-border bg-surface p-5">
      <div className="flex flex-wrap items-center justify-between gap-3">
        <div className="flex items-center gap-2.5">
          <HeartPulse className="size-4 text-muted" aria-hidden="true" />
          <h2 className="text-sm font-semibold text-foreground">
            Hardware Diagnostics
          </h2>
          {diagnostics?.simulated && (
            <span className="rounded border border-gold/50 px-1 font-mono text-[10px] font-semibold leading-4 text-foreground">
              SIMULATED
            </span>
          )}
        </div>
        <div className="flex items-center gap-3">
          {diagnostics?.updated_at && (
            <p className="font-mono text-[11px] text-muted">
              updated {formatTime(diagnostics.updated_at)}
            </p>
          )}
          <button
            type="button"
            onClick={() => void recheckHardware()}
            disabled={backend !== "online" || refreshing}
            className="inline-flex items-center gap-1.5 rounded-lg border border-border bg-surface-2 px-2.5 py-1.5 text-xs font-medium text-foreground transition-colors hover:bg-border/40 disabled:cursor-not-allowed disabled:opacity-50"
          >
            <RefreshCw
              className={`size-3.5 ${refreshing ? "animate-spin" : ""}`}
              aria-hidden="true"
            />
            Re-check
          </button>
        </div>
      </div>

      {backend === "offline" ? (
        <Notice>
          Mirality Core is not reachable at {API_BASE_URL}. Retrying every few
          seconds.
          {error && <span className="mt-1 block font-mono text-[11px]">{error}</span>}
        </Notice>
      ) : !diagnostics ? (
        <Notice>Loading hardware diagnostics…</Notice>
      ) : (
        <>
          {error && (
            <p className="mt-3 font-mono text-[11px] text-red-500">{error}</p>
          )}
          <ul className="mt-4 divide-y divide-border overflow-hidden rounded-xl border border-border bg-surface-2/40">
            {diagnostics.checks.map((check) => (
              <CheckRow key={check.id} check={check} />
            ))}
          </ul>
        </>
      )}
    </section>
  );
}
