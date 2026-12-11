import { SidebarNavigation } from "@/components/sidebar-navigation";

export function FloatingSidebar() {
  return (
    <aside className="dark hidden w-62 shrink-0 flex-col overflow-hidden rounded-2xl border border-border bg-surface shadow-sm lg:flex">
      <div className="border-b border-border px-5 py-4">
        <p className="font-mono text-[11px] font-medium uppercase tracking-[0.2em] text-muted">
          Navigation
        </p>
      </div>
      <SidebarNavigation />
      <div className="border-t border-border px-5 py-3">
        <p className="font-mono text-[11px] text-muted">
          Mirality <span className="text-gold">·</span> Phase 1
        </p>
      </div>
    </aside>
  );
}
