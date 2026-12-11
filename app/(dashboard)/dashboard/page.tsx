import { PageHeader } from "@/components/page-header";
import { RobotConnectionStatus } from "@/components/robot-connection-status";
import {
  Activity,
  ArrowRight,
  BarChart3,
  Bot,
  HeartPulse,
} from "lucide-react";
import type { Metadata } from "next";
import Link from "next/link";

export const metadata: Metadata = {
  title: "Dashboard",
};

const PLACEHOLDER_SECTIONS = [
  {
    title: "Robot Statistics",
    description: "Utilization, uptime, and performance metrics will appear here.",
    icon: BarChart3,
  },
  {
    title: "Active Robots",
    description: "Connected robots in your fleet will be listed here.",
    icon: Bot,
  },
  {
    title: "System Health",
    description: "Service and hardware health indicators will appear here.",
    icon: HeartPulse,
  },
];

export default function DashboardPage() {
  return (
    <div className="flex flex-col gap-6">
      <PageHeader
        title="Dashboard"
        description="Welcome to Mirality — your central environment for managing, monitoring, and interacting with robotic systems."
      />

      <section className="rounded-2xl border border-border bg-surface p-5">
        <div className="flex flex-wrap items-center justify-between gap-4">
          <div className="flex items-center gap-4">
            <div className="flex size-11 items-center justify-center rounded-xl border border-border bg-surface-2">
              <Bot className="size-5 text-muted" aria-hidden="true" />
            </div>
            <div>
              <h2 className="text-sm font-semibold text-foreground">
                Robot Connection
              </h2>
              <p className="text-sm text-muted">
                No robot is currently connected to Mirality.
              </p>
            </div>
          </div>
          <RobotConnectionStatus status="disconnected" />
        </div>
        <div className="mt-4 border-t border-border pt-4">
          <Link
            href="/control-robot"
            className="inline-flex items-center gap-1.5 text-sm font-medium text-primary transition-colors hover:text-teal-hover"
          >
            Go to Control Robot
            <ArrowRight className="size-3.5" aria-hidden="true" />
          </Link>
        </div>
      </section>

      <section className="grid gap-4 sm:grid-cols-2 xl:grid-cols-3">
        {PLACEHOLDER_SECTIONS.map((section) => {
          const Icon = section.icon;
          return (
            <div
              key={section.title}
              className="rounded-2xl border border-border bg-surface p-5"
            >
              <div className="flex items-center gap-2.5">
                <Icon className="size-4 text-muted" aria-hidden="true" />
                <h2 className="text-sm font-semibold text-foreground">
                  {section.title}
                </h2>
              </div>
              <div className="mt-4 flex h-24 items-center justify-center rounded-xl border border-dashed border-border bg-surface-2/60">
                <p className="px-4 text-center text-xs leading-relaxed text-muted">
                  {section.description}
                </p>
              </div>
            </div>
          );
        })}
      </section>

      <section className="rounded-2xl border border-border bg-surface p-5">
        <div className="flex items-center gap-2.5">
          <Activity className="size-4 text-muted" aria-hidden="true" />
          <h2 className="text-sm font-semibold text-foreground">
            Recent Activity
          </h2>
        </div>
        <div className="mt-4 flex h-32 items-center justify-center rounded-xl border border-dashed border-border bg-surface-2/60">
          <p className="px-4 text-center text-xs leading-relaxed text-muted">
            Robot events, training runs, and system activity will be shown here
            once data is available.
          </p>
        </div>
      </section>
    </div>
  );
}
