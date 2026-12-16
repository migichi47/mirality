import { PageHeader } from "@/components/page-header";
import { LeRobotRecordDashboard } from "@/components/recording/lerobot-record-dashboard";
import { getNavItem } from "@/lib/navigation";
import type { Metadata } from "next";

const item = getNavItem("/lerobot-record")!;

export const metadata: Metadata = {
  title: item.label,
};

export default function Page() {
  return (
    <div className="flex flex-col gap-6">
      <PageHeader title={item.label} />
      <LeRobotRecordDashboard />
    </div>
  );
}
