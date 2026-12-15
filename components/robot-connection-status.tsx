import { Bot } from "lucide-react";

export type RobotConnectionState =
  | "connected"
  | "partial"
  | "connecting"
  | "disconnected"
  | "unknown"
  | "offline";

export const CONNECTION_STATE_CONFIG: Record<
  RobotConnectionState,
  { label: string; dotClass: string; textClass: string }
> = {
  connected: {
    label: "Connected",
    dotClass: "bg-primary",
    textClass: "text-foreground",
  },
  partial: {
    label: "Partial",
    dotClass: "bg-gold",
    textClass: "text-foreground",
  },
  connecting: {
    label: "Connecting",
    dotClass: "bg-gold animate-pulse",
    textClass: "text-foreground",
  },
  disconnected: {
    label: "Disconnected",
    dotClass: "bg-red-500",
    textClass: "text-muted",
  },
  unknown: {
    label: "Unknown",
    dotClass: "bg-muted",
    textClass: "text-muted",
  },
  offline: {
    label: "Backend offline",
    dotClass: "bg-red-500",
    textClass: "text-muted",
  },
};

type RobotConnectionStatusProps = {
  status?: RobotConnectionState;
  simulated?: boolean;
  className?: string;
};

export function RobotConnectionStatus({
  status = "disconnected",
  simulated = false,
  className,
}: RobotConnectionStatusProps) {
  const config = CONNECTION_STATE_CONFIG[status];
  const label = simulated ? `${config.label} (simulated)` : config.label;

  return (
    <div
      className={`inline-flex items-center gap-2 rounded-full border border-border bg-surface-2
        px-3 py-1.5 ${className ?? ""}`}
      role="status"
      aria-label={`Robot status: ${label}`}
      title={`Robot status: ${label}`}
    >
      <Bot className="size-4 text-muted" aria-hidden="true" />
      <span
        className={`size-2 rounded-full ${config.dotClass}`}
        aria-hidden="true"
      />
      <span className={`text-xs font-medium hidden sm:inline ${config.textClass}`}>
        {config.label}
      </span>
      {simulated && (
        <span className="rounded border border-gold/50 px-1 font-mono text-[10px] font-semibold leading-4 text-gold">
          SIM
        </span>
      )}
    </div>
  );
}
