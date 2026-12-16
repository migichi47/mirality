import { UserGuide } from "@/components/guide/user-guide";
import { PageHeader } from "@/components/page-header";
import { getNavItem } from "@/lib/navigation";
import type { Metadata } from "next";

const item = getNavItem("/guide")!;

export const metadata: Metadata = {
  title: item.label,
};

export default function Page() {
  return (
    <div className="flex flex-col gap-6">
      <PageHeader title={item.label} />
      <UserGuide />
    </div>
  );
}
