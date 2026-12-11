import { DashboardLayout } from "@/components/layout/dashboard-layout";
import { MiralityLogo } from "@/components/mirality-logo";
import type { ReactNode } from "react";

export default function DashboardGroupLayout({
  children,
}: {
  children: ReactNode;
}) {
  return <DashboardLayout logo={<MiralityLogo />}>{children}</DashboardLayout>;
}
