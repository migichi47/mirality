"use client";

import { ADVANCED_NAV_ITEMS, NAV_ITEMS, type NavItem } from "@/lib/navigation";
import Link from "next/link";
import { usePathname } from "next/navigation";

type SidebarNavigationProps = {
  onNavigate?: () => void;
};

export function SidebarNavigation({ onNavigate }: SidebarNavigationProps) {
  const pathname = usePathname();
  const renderItem = (item: NavItem) => {
    const isActive = pathname === item.href;
    const Icon = item.icon;

    return (
      <li key={item.href}>
        <Link
          href={item.href}
          onClick={onNavigate}
          aria-current={isActive ? "page" : undefined}
          className={`group flex items-center gap-3 rounded-lg px-3 py-2.5 text-sm font-medium transition-colors ${
            isActive
              ? "bg-primary/10 text-primary"
              : "text-muted hover:bg-surface-2 hover:text-foreground"
          }`}
        >
          <Icon
            className={`size-4.5 shrink-0 transition-colors ${
              isActive ? "text-primary" : "text-muted group-hover:text-gold"
            }`}
            aria-hidden="true"
          />
          <span className="truncate">{item.label}</span>
        </Link>
      </li>
    );
  };

  return (
    <nav aria-label="Primary" className="flex-1 overflow-y-auto px-3 py-4">
      <ul className="space-y-1">{NAV_ITEMS.map(renderItem)}</ul>
      <p className="mt-6 px-3 pb-2 font-mono text-[10px] font-medium uppercase tracking-[0.18em] text-muted">
        Advanced
      </p>
      <ul className="space-y-1">{ADVANCED_NAV_ITEMS.map(renderItem)}</ul>
    </nav>
  );
}
