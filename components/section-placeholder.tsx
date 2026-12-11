import type { NavItem } from "@/lib/navigation";
import { PageHeader } from "@/components/page-header";

type SectionPlaceholderProps = {
  item: NavItem;
};

export function SectionPlaceholder({ item }: SectionPlaceholderProps) {
  const Icon = item.icon;

  return (
    <div className="flex h-full flex-col gap-6">
      <PageHeader title={item.label} description={item.description} />

      <div className="flex flex-1 items-center justify-center rounded-2xl border border-dashed border-border bg-surface/60 p-10">
        <div className="flex max-w-sm flex-col items-center gap-3 text-center">
          <div className="flex size-12 items-center justify-center rounded-xl border border-border bg-surface-2">
            <Icon className="size-5 text-muted" aria-hidden="true" />
          </div>
          <p className="text-sm font-medium text-foreground">
            {item.label} is coming in a future phase
          </p>
          <p className="text-sm leading-relaxed text-muted">
            This area is reserved and ready for development. {item.description}
          </p>
        </div>
      </div>
    </div>
  );
}
