import { DeviceReadinessOverview } from "@/components/devices/device-readiness-overview";
import { HardwareDiagnostics } from "@/components/hardware/hardware-diagnostics";
import { JointTelemetry } from "@/components/hardware/joint-telemetry";
import { RobotConnectionCard } from "@/components/hardware/robot-connection-card";
import { KerDeviceCard } from "@/components/ker/ker-device-card";
import { PageHeader } from "@/components/page-header";
import { Activity, BarChart3, Bot } from "lucide-react";
import type { Metadata } from "next";

export const metadata: Metadata = {
  title: "Dashboard",
};

const PLACEHOLDER_SECTIONS = [
  {
    title: "Robot Statistics",
    description:
      "Utilization, uptime, and performance metrics will appear here.",
    icon: BarChart3,
  },
  {
    title: "Active Robots",
    description: "Connected robots in your fleet will be listed here.",
    icon: Bot,
  },
];

export default function DashboardPage() {
  return (
    <div className="flex flex-col gap-6">
      <PageHeader title="Dashboard" />

      <RobotConnectionCard />

      <DeviceReadinessOverview />

      <KerDeviceCard />

      <JointTelemetry />

      <HardwareDiagnostics />

      <section className="grid gap-4 sm:grid-cols-2">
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
