import { LeaderList } from "@/components/leaders/leader-list";
import { PageHeader } from "@/components/page-header";
import type { Metadata } from "next";

export const metadata: Metadata = {
  title: "Leader Devices",
};

export default function LeaderDevicesPage() {
  return (
    <div className="flex flex-col gap-6">
      <PageHeader title="Leader Devices" />
      <p className="-mt-2 text-sm text-muted">
        Monitor the KER leader arm. Device detection, connection tests, and
        encoder streaming controls are available on the dashboard.
      </p>
      <LeaderList />
    </div>
  );
}
