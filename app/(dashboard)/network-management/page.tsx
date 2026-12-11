import { SectionPlaceholder } from "@/components/section-placeholder";
import { getNavItem } from "@/lib/navigation";
import type { Metadata } from "next";

const item = getNavItem("/network-management")!;

export const metadata: Metadata = {
  title: item.label,
};

export default function Page() {
  return <SectionPlaceholder item={item} />;
}
