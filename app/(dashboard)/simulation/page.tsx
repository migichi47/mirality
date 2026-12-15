import { JointTelemetry } from "@/components/hardware/joint-telemetry";
import { PageHeader } from "@/components/page-header";
import { SimPanel } from "@/components/simulation/sim-panel";
import { SimViewport } from "@/components/simulation/sim-viewport";
import type { Metadata } from "next";

export const metadata: Metadata = {
  title: "Simulation",
};

export default function SimulationPage() {
  return (
    <div className="flex flex-col gap-6">
      <PageHeader title="Simulation" />

      <p className="-mt-2 text-sm text-muted">
        Virtual OpenArm 2.0 driven by real MuJoCo physics. All state on this
        page is simulated.
      </p>

      <div className="grid gap-6 xl:grid-cols-3">
        <div className="xl:col-span-2">
          <SimViewport />
        </div>
        <SimPanel />
      </div>

      <JointTelemetry />
    </div>
  );
}
