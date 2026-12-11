"use client";

import { AuthButtons } from "@/components/auth-buttons";
import { MiralityLogo } from "@/components/mirality-logo";
import { RobotConnectionStatus } from "@/components/robot-connection-status";
import { ThemeToggle } from "@/components/theme-toggle";
import { Menu } from "lucide-react";
import Link from "next/link";

type FloatingHeaderProps = {
  onOpenMenu: () => void;
};

export function FloatingHeader({ onOpenMenu }: FloatingHeaderProps) {
  return (
    <header className="dark flex h-16 shrink-0 items-center justify-between gap-3 rounded-2xl border border-border bg-surface px-4 shadow-sm sm:px-5">
      <div className="flex min-w-0 items-center gap-2">
        <button
          type="button"
          onClick={onOpenMenu}
          aria-label="Open navigation menu"
          className="inline-flex size-9 items-center justify-center rounded-lg border border-border bg-surface-2 text-muted transition-colors hover:text-foreground lg:hidden"
        >
          <Menu className="size-4" aria-hidden="true" />
        </button>
        <Link
          href="/dashboard"
          aria-label="Mirality dashboard"
          className="inline-flex items-center"
        >
          <MiralityLogo />
        </Link>
      </div>

      <div className="flex items-center gap-2 sm:gap-3">
        <RobotConnectionStatus status="disconnected" />
        <ThemeToggle />
        <AuthButtons />
      </div>
    </header>
  );
}
