import { PageHeader } from "@/components/page-header";
import { RecordingsLibrary } from "@/components/recordings/recordings-library";
import { getNavItem } from "@/lib/navigation";
import type { Metadata } from "next";

const item = getNavItem("/recordings")!;

export const metadata: Metadata = {
  title: item.label,
};

export default function Page() {
  return (
    <div className="flex flex-col gap-6">
      <PageHeader title={item.label} />
      <RecordingsLibrary />
    </div>
  );
}
