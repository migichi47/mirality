import fs from "node:fs";
import path from "node:path";

type MiralityLogoProps = {
  className?: string;
};

function findAsset(names: string[]): string | undefined {
  return names.find((name) =>
    fs.existsSync(path.join(process.cwd(), "public", name)),
  );
}

/**
 * Official Mirality logo.
 *
 * Assets are resolved from `public/` in this order:
 *   - light mode: logo.svg → logo.webp → logo.png
 *   - dark mode:  logo-dark.svg → logo-dark.webp → logo-dark.png
 *
 * When only a dark asset exists, the wordmark placeholder is shown in light
 * mode and the dark asset in dark mode. With no assets at all, the wordmark
 * placeholder is rendered for both themes.
 */
export function MiralityLogo({ className }: MiralityLogoProps) {
  const light = findAsset(["logo.svg", "logo.webp", "logo.png"]);
  const dark = findAsset([
    "logo-dark.svg",
    "logo-dark.webp",
    "logo-dark.png",
  ]);

  if (light || dark) {
    return (
      <span className={`inline-flex items-center ${className ?? ""}`}>
        {light ? (
          // eslint-disable-next-line @next/next/no-img-element
          <img
            src={`/${light}`}
            alt="Mirality"
            className={`h-7 w-auto ${dark ? "dark:hidden" : ""}`}
          />
        ) : (
          // Placeholder wordmark for light mode — replace by adding public/logo.svg (or .webp/.png)
          <span
            className="inline-flex select-none items-baseline gap-0.5 dark:hidden"
            aria-label="Mirality"
          >
            <span className="text-lg font-semibold tracking-tight text-foreground">
              mirality
            </span>
            <span className="size-1.5 rounded-full bg-gold" aria-hidden="true" />
          </span>
        )}
        {dark && (
          // eslint-disable-next-line @next/next/no-img-element
          <img
            src={`/${dark}`}
            alt="Mirality"
            className="hidden h-7 w-auto dark:block"
          />
        )}
      </span>
    );
  }

  // Placeholder wordmark — replace by adding public/logo.svg (or .webp/.png)
  return (
    <span
      className={`inline-flex select-none items-baseline gap-0.5 ${className ?? ""}`}
      aria-label="Mirality"
    >
      <span className="text-lg font-semibold tracking-tight text-foreground">
        mirality
      </span>
      <span className="size-1.5 rounded-full bg-gold" aria-hidden="true" />
    </span>
  );
}
