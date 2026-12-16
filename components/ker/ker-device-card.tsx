"use client";

import { useKer } from "@/components/ker/use-ker";
import {
  runKerDetect,
  runKerDiagnostics,
  runKerPing,
  startKerStream,
  stopKerStream,
} from "@/lib/ker-store";
import type { KerPhase, KerStatus } from "@/lib/mirality-api";
import { API_BASE_URL } from "@/lib/mirality-api";
import { CirclePlay, CircleStop, Radar, RefreshCw, Usb, Wrench } from "lucide-react";

const PHASE_CONFIG: Record<KerPhase, { label: string; dotClass: string }> = {
  not_checked: { label: "Not checked", dotClass: "bg-muted" },
  not_detected: { label: "Not detected", dotClass: "bg-red-500" },
  usb_detected: { label: "USB detected", dotClass: "bg-gold" },
  permission_denied: { label: "Permission issue", dotClass: "bg-gold" },
  dependencies_missing: { label: "Dependencies missing", dotClass: "bg-gold" },
  connected: { label: "KER connected", dotClass: "bg-primary" },
  streaming: { label: "Encoder streaming", dotClass: "bg-primary animate-pulse" },
  stream_idle: { label: "Stream idle", dotClass: "bg-gold animate-pulse" },
  stopped: { label: "Streaming stopped", dotClass: "bg-muted" },
  lost: { label: "Connection lost", dotClass: "bg-red-500" },
  error: { label: "Error", dotClass: "bg-red-500" },
};

const STREAM_START_PHASES: KerPhase[] = [
  "usb_detected",
  "connected",
  "stopped",
  "lost",
  "stream_idle",
];

function flag(value: boolean | null, yes: string, no: string): string {
  return value === null ? "Unknown" : value ? yes : no;
}

function describe(ker: ReturnType<typeof useKer>, status: KerStatus | null): string {
  if (ker.backend === "offline") {
    return `Mirality Core is not reachable at ${API_BASE_URL}. Start the backend service to manage the KER.`;
  }
  if (ker.backend === "connecting" || !status) {
    return "Contacting Mirality Core…";
  }
  const hint = status.usb.hint ?? status.hint;
  switch (status.phase) {
    case "not_checked":
      return "The KER leader has not been checked yet. Run a device check.";
    case "not_detected":
      return (
        hint ??
        "The KER device (USB 303a:4002) is not visible inside Ubuntu. USB passthrough via usbipd-win may be required."
      );
    case "usb_detected":
      return "The KER is visible on the USB bus. Run a connection test (ping) to verify communication.";
    case "permission_denied":
      return "The KER is visible but the current user cannot access the device node. Check the udev rule.";
    case "dependencies_missing":
      return "The KER is visible but required software is missing. See the setup notes below.";
    case "connected":
      return `KER communication verified${status.ping.firmware ? ` (firmware ${status.ping.firmware})` : ""}. Encoder streaming can be started.`;
    case "streaming":
      return "Encoder telemetry is streaming from the KER leader.";
    case "stream_idle":
      return "The stream process is running but no encoder frames have arrived. Press the green button on the KER display to begin encoder streaming.";
    case "stopped":
      return "Encoder streaming was stopped. The device remains detected.";
    case "lost":
      return "The encoder stream ended unexpectedly. You can restart it below.";
    default:
      return status.stream.error ?? "The KER reported an error. See diagnostics below.";
  }
}

function EncoderTable({ status }: { status: KerStatus }) {
  const frame = status.telemetry;
  if (!frame) {
    return (
      <div className="mt-4 flex h-20 items-center justify-center rounded-xl border border-dashed border-border bg-surface-2/60">
        <p className="px-4 text-center text-xs leading-relaxed text-muted">
          No encoder frames yet.
          {status.stream.state === "running" &&
            " Press the green button on the KER display to begin streaming."}
        </p>
      </div>
    );
  }
  return (
    <div className="mt-4">
      <div className="flex flex-wrap items-center gap-x-4 gap-y-1 text-xs text-muted">
        <span>
          Rate: <span className="font-medium text-foreground">{frame.rate_hz.toFixed(1)} Hz</span>
        </span>
        <span>
          Frames: <span className="font-medium text-foreground">{frame.received}</span>
        </span>
        <span>
          Lost: <span className="font-medium text-foreground">{frame.lost}</span>
        </span>
        <span>
          Checksum errors:{" "}
          <span className="font-medium text-foreground">{frame.checksum_errors}</span>
        </span>
        <span>
          Last update:{" "}
          <span className="font-medium text-foreground">
            {new Date(frame.captured_at).toLocaleTimeString()}
          </span>
        </span>
        {status.stream.stale && (
          <span className="rounded-full border border-gold/50 bg-gold/10 px-2 py-0.5 font-medium text-foreground">
            Stale
          </span>
        )}
      </div>
      <div className="mt-2 grid gap-3 sm:grid-cols-2">
        {(["right", "left"] as const).map((arm) => (
          <div
            key={arm}
            className="rounded-xl border border-border bg-surface-2/60 px-3 py-2"
          >
            <p className="text-xs font-semibold capitalize text-foreground">{arm} arm</p>
            <dl className="mt-1.5 grid grid-cols-4 gap-x-3 gap-y-1">
              {frame.channels
                .filter((channel) => channel.arm === arm)
                .map((channel) => (
                  <div key={channel.id} className="min-w-0">
                    <dt className="truncate text-[10px] uppercase text-muted">
                      {channel.joint}
                      <span className="ml-0.5 text-muted/70">#{channel.id}</span>
                    </dt>
                    <dd className="font-mono text-xs text-foreground">
                      {channel.angle_deg === null ? "—" : channel.angle_deg.toFixed(2)}
                    </dd>
                  </div>
                ))}
            </dl>
          </div>
        ))}
      </div>
    </div>
  );
}

export function KerDeviceCard() {
  const ker = useKer();
  const status = ker.status;
  const phase: KerPhase = ker.backend === "offline" ? "error" : (status?.phase ?? "not_checked");
  const config = PHASE_CONFIG[phase];
  const streamState = status?.stream.state ?? "stopped";
  const busy = ker.busy !== null || streamState === "starting" || streamState === "stopping";
  const online = ker.backend === "online";

  const canDetect = online && ker.busy === null;
  const canPing =
    canDetect && status !== null && status.phase !== "not_checked" && streamState === "stopped";
  const canStartStream =
    canDetect &&
    status !== null &&
    STREAM_START_PHASES.includes(status.phase) &&
    streamState === "stopped";
  const canStopStream = online && ker.busy === null && streamState === "running";

  const setupNotes = ker.diagnostics?.setup_notes ?? [];

  const buttonClass =
    "inline-flex items-center gap-1.5 rounded-lg border border-border bg-surface-2 px-3 py-1.5 text-xs font-medium text-foreground transition-colors hover:border-primary/50 disabled:cursor-not-allowed disabled:opacity-40";

  return (
    <section className="rounded-2xl border border-border bg-surface p-5">
      <div className="flex flex-wrap items-center gap-4">
        <div className="flex size-11 items-center justify-center rounded-xl border border-border bg-surface-2">
          <Usb className="size-5 text-muted" aria-hidden="true" />
        </div>
        <div className="min-w-0 flex-1">
          <div className="flex flex-wrap items-center gap-2">
            <h2 className="text-sm font-semibold text-foreground">KER Leader Device</h2>
            <span className="inline-flex items-center gap-1.5 rounded-full border border-border bg-surface-2 px-2 py-0.5 text-xs font-medium text-foreground">
              <span className={`size-2 rounded-full ${config.dotClass}`} aria-hidden="true" />
              {config.label}
            </span>
          </div>
          <p className="mt-1 text-sm text-muted" aria-live="polite">
            {describe(ker, status)}
          </p>
        </div>
      </div>

      {ker.error && (
        <p className="mt-4 rounded-xl border border-red-500/40 bg-red-500/10 px-3 py-2 text-xs leading-relaxed text-foreground">
          {ker.error}
        </p>
      )}

      {status && (
        <dl className="mt-4 grid grid-cols-2 gap-3 sm:grid-cols-4">
          {[
            ["USB ID", status.usb.device?.usb_id ?? "303a:4002"],
            [
              "Firmware",
              status.ping.firmware
                ? `${status.ping.firmware}${status.ping.firmware_matches === false ? " (unexpected)" : ""}`
                : "Unknown",
            ],
            ["Hardware", status.ping.hardware ?? "Unknown"],
            [
              "Device access",
              flag(status.usb.device?.accessible ?? null, "OK", "Denied"),
            ],
            [
              "Ping",
              status.ping.attempted
                ? flag(status.ping.ok, "OK", "Failed")
                : "Not run",
            ],
            [
              "Stream",
              streamState === "running"
                ? `Running${status.stream.stale ? " (stale)" : ""}`
                : streamState === "failed"
                  ? "Failed"
                  : streamState.charAt(0).toUpperCase() + streamState.slice(1),
            ],
            ["Device node", status.usb.device?.dev_node ?? "—"],
            [
              "lsusb",
              status.usb.lsusb_available
                ? flag(status.usb.lsusb_saw_device, "Sees device", "No device")
                : "Not installed",
            ],
          ].map(([label, value]) => (
            <div
              key={label}
              className="rounded-xl border border-border bg-surface-2/60 px-3 py-2"
            >
              <dt className="text-xs text-muted">{label}</dt>
              <dd className="mt-0.5 truncate text-sm font-medium text-foreground">{value}</dd>
            </div>
          ))}
        </dl>
      )}

      {status && <EncoderTable status={status} />}

      {setupNotes.length > 0 && (
        <div className="mt-4 rounded-xl border border-gold/40 bg-gold/10 px-3 py-2">
          <p className="text-xs font-semibold text-foreground">Setup notes</p>
          <ul className="mt-1 list-inside list-disc text-xs leading-relaxed text-foreground">
            {setupNotes.map((note) => (
              <li key={note}>{note}</li>
            ))}
          </ul>
        </div>
      )}

      <div className="mt-4 flex flex-wrap items-center gap-2 border-t border-border pt-4">
        <button
          type="button"
          className={buttonClass}
          disabled={!canDetect}
          onClick={() => void runKerDetect()}
        >
          <Radar className="size-3.5" aria-hidden="true" />
          {ker.busy === "detect" ? "Checking…" : "Check device"}
        </button>
        <button
          type="button"
          className={buttonClass}
          disabled={!canDetect}
          onClick={() => void runKerDiagnostics()}
        >
          <Wrench className="size-3.5" aria-hidden="true" />
          {ker.busy === "diagnostics" ? "Running…" : "Run diagnostics"}
        </button>
        <button
          type="button"
          className={buttonClass}
          disabled={!canPing}
          onClick={() => void runKerPing()}
        >
          <RefreshCw className="size-3.5" aria-hidden="true" />
          {ker.busy === "ping" ? "Pinging…" : "Connection test"}
        </button>
        {streamState === "running" ? (
          <button
            type="button"
            className={buttonClass}
            disabled={!canStopStream || busy}
            onClick={() => void stopKerStream()}
          >
            <CircleStop className="size-3.5" aria-hidden="true" />
            {ker.busy === "stream_stop" ? "Stopping…" : "Stop streaming"}
          </button>
        ) : (
          <button
            type="button"
            className={buttonClass}
            disabled={!canStartStream || busy}
            onClick={() => void startKerStream()}
          >
            <CirclePlay className="size-3.5" aria-hidden="true" />
            {ker.busy === "stream_start" ? "Starting…" : "Start encoder stream"}
          </button>
        )}
      </div>
    </section>
  );
}
