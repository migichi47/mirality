import Link from "next/link";

export function AuthButtons() {
  return (
    <div className="flex items-center gap-2">
      <Link
        href="/login"
        className="hidden rounded-lg px-3 py-2 text-sm font-medium text-muted transition-colors hover:text-foreground sm:inline-flex"
      >
        Log In
      </Link>
      <Link
        href="/signup"
        className="inline-flex items-center rounded-lg bg-primary px-3.5 py-2 text-sm font-medium text-primary-foreground transition-colors hover:bg-teal-hover hover:text-primary-foreground"
      >
        Sign Up
      </Link>
    </div>
  );
}
