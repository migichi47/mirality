"use client";

import { FloatingHeader } from "@/components/layout/floating-header";
import { FloatingSidebar } from "@/components/layout/floating-sidebar";
import { SidebarNavigation } from "@/components/sidebar-navigation";
import { X } from "lucide-react";
import { usePathname } from "next/navigation";
import { useEffect, useState, type ReactNode } from "react";

type DashboardLayoutProps = {
  logo: ReactNode;
  children: ReactNode;
};

export function DashboardLayout({ logo, children }: DashboardLayoutProps) {
  const [menuOpen, setMenuOpen] = useState(false);
  const pathname = usePathname();
  const [lastPathname, setLastPathname] = useState(pathname);

  if (pathname !== lastPathname) {
    setLastPathname(pathname);
    setMenuOpen(false);
  }

  useEffect(() => {
    if (!menuOpen) return;
    const onKeyDown = (event: KeyboardEvent) => {
      if (event.key === "Escape") setMenuOpen(false);
    };
    window.addEventListener("keydown", onKeyDown);
    return () => window.removeEventListener("keydown", onKeyDown);
  }, [menuOpen]);

  return (
    <div className="flex h-dvh gap-4 overflow-hidden p-3 sm:p-4">
      <FloatingSidebar />

      {/* Mobile navigation drawer — slides in from the left, floats with
          spacing and rounding on all corners like the desktop sidebar */}
      <div
        className={`fixed inset-0 z-50 lg:hidden ${menuOpen ? "" : "pointer-events-none"}`}
        role="dialog"
        aria-modal="true"
        aria-hidden={!menuOpen}
        inert={!menuOpen}
      >
        <button
          type="button"
          aria-label="Close navigation menu"
          onClick={() => setMenuOpen(false)}
          className={`absolute inset-0 bg-black/50 backdrop-blur-sm transition-opacity duration-300 ${
            menuOpen ? "opacity-100" : "opacity-0"
          }`}
        />
        <div
          className={`absolute inset-y-3 left-3 flex w-70 flex-col overflow-hidden rounded-2xl border border-border bg-surface shadow-xl transition-transform duration-300 ease-out ${
            menuOpen ? "translate-x-0" : "-translate-x-[calc(100%+1rem)]"
          }`}
        >
          <div className="flex items-center justify-between border-b border-border px-5 py-4">
            {logo}
            <button
              type="button"
              onClick={() => setMenuOpen(false)}
              aria-label="Close navigation menu"
              className="inline-flex size-8 items-center justify-center rounded-lg text-muted transition-colors hover:bg-surface-2 hover:text-foreground"
            >
              <X className="size-4" aria-hidden="true" />
            </button>
          </div>
          <SidebarNavigation onNavigate={() => setMenuOpen(false)} />
        </div>
      </div>

      <div className="flex min-w-0 flex-1 flex-col gap-4">
        <FloatingHeader logo={logo} onOpenMenu={() => setMenuOpen(true)} />
        <main className="min-h-0 flex-1 overflow-y-auto rounded-2xl">
          <div className="mx-auto h-full max-w-6xl p-4 sm:p-6">{children}</div>
        </main>
      </div>
    </div>
  );
}
