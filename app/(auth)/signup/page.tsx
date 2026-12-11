import { MiralityLogo } from "@/components/mirality-logo";
import { ArrowLeft } from "lucide-react";
import type { Metadata } from "next";
import Link from "next/link";

export const metadata: Metadata = {
  title: "Sign Up",
};

export default function SignupPage() {
  return (
    <main className="flex min-h-dvh items-center justify-center p-4">
      <div className="w-full max-w-sm rounded-2xl border border-border bg-surface p-8 shadow-sm">
        <span className="dark inline-flex rounded-md bg-surface px-2 py-1">
          <MiralityLogo />
        </span>
        <h1 className="mt-6 text-xl font-semibold tracking-tight text-foreground">
          Create your Mirality account
        </h1>
        <p className="mt-1.5 text-sm leading-relaxed text-muted">
          Authentication will be enabled in a future phase. This page is a
          placeholder.
        </p>
        <form className="mt-6 space-y-4" aria-hidden="true">
          <input
            type="text"
            placeholder="Name"
            disabled
            className="w-full rounded-lg border border-border bg-surface-2 px-3 py-2.5 text-sm text-muted"
          />
          <input
            type="email"
            placeholder="Email"
            disabled
            className="w-full rounded-lg border border-border bg-surface-2 px-3 py-2.5 text-sm text-muted"
          />
          <input
            type="password"
            placeholder="Password"
            disabled
            className="w-full rounded-lg border border-border bg-surface-2 px-3 py-2.5 text-sm text-muted"
          />
          <button
            type="button"
            disabled
            className="w-full rounded-lg bg-primary/50 px-4 py-2.5 text-sm font-medium text-primary-foreground"
          >
            Sign Up
          </button>
        </form>
        <Link
          href="/dashboard"
          className="mt-6 inline-flex items-center gap-1.5 text-sm font-medium text-primary transition-colors hover:text-teal-hover"
        >
          <ArrowLeft className="size-3.5" aria-hidden="true" />
          Back to Dashboard
        </Link>
      </div>
    </main>
  );
}
