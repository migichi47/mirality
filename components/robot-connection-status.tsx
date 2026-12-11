import { Bot } from "lucide-react";

export type RobotConnectionState =
  | "connected"
  | "connecting"
  | "disconnected";

const STATE_CONFIG: Record<
  RobotConnectionState,
  { label: string; dotClass: string; textClass: string }
> = {
  connected: {
    label: "Connected",
    dotClass: "bg-primary",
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
};

type RobotConnectionStatusProps = {
  status?: RobotConnectionState;
  className?: string;
};

export function RobotConnectionStatus({
  status = "disconnected",
  className,
}: RobotConnectionStatusProps) {
  const config = STATE_CONFIG[status];

  return (
    <div
      className={`inline-flex items-center gap-2 rounded-full border border-border bg-surface-2
        px-3 py-1.5 ${className ?? ""}`}
      role="status"
      aria-label={`Robot status: ${config.label}`}
    >
      <Bot className="size-4 text-muted" aria-hidden="true" />
      <span
        className={`size-2 rounded-full ${config.dotClass}`}
        aria-hidden="true"
      />
      <span className={`text-xs font-medium hidden sm:inline ${config.textClass}`}>
        {config.label}
      </span>
    </div>
  );
}
