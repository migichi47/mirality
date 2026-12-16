import { ControlRobotDashboard } from "@/components/control-robot/control-robot-dashboard";
import { PageHeader } from "@/components/page-header";
import { getNavItem } from "@/lib/navigation";
import type { Metadata } from "next";

const item = getNavItem("/control-robot")!;

export const metadata: Metadata = {
  title: item.label,
};

export default function Page() {
  return (
    <div className="flex flex-col gap-6">
      <PageHeader title={item.label} />
      <ControlRobotDashboard />
    </div>
  );
}
