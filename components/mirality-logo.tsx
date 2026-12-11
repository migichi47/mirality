"use client";

import { useEffect, useRef, useState } from "react";

type MiralityLogoProps = {
  className?: string;
};

const CANDIDATES = ["/logo.svg", "/logo.webp", "/logo.png"];
export function MiralityLogo({ className }: MiralityLogoProps) {
  const [index, setIndex] = useState(0);
  const imgRef = useRef<HTMLImageElement>(null);
  const checkedRef = useRef(false);
  const src = CANDIDATES[index];

  useEffect(() => {
    const img = imgRef.current;
    if (
      !checkedRef.current &&
      img &&
      img.complete &&
      img.naturalWidth === 0 &&
      img.getAttribute("src") === CANDIDATES[0]
    ) {
      checkedRef.current = true;
      setIndex(1);
    }
  }, []);

  if (!src) {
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

  return (
    <span className={`inline-flex items-center justify-center object-cover w-25 overflow-hidden
      ${className ?? ""}`}>
      {/* eslint-disable-next-line @next/next/no-img-element */}
      <img
        ref={imgRef}
        src={src}
        alt="Mirality logo"
        className="min-w-40 w-40"
        onError={() => setIndex((i) => i + 1)}
      />
    </span>
  );
}
