import { LeaderDevicesPanel } from "@/components/leaders/leader-devices-panel";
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
        Pair and manage devices that command the robot. Phone leaders may only
        drive the MuJoCo simulation — physical robot control is rejected.
      </p>
      <LeaderDevicesPanel />
    </div>
  );
}
