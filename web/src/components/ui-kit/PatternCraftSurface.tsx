import type { CSSProperties } from "react";

export type PatternVariant =
  | "dashed-top-fade"
  | "top-fade-grid"
  | "dual-accent-grid"
  | "diagonal-cross"
  | "dot-matrix-fade";

const PATTERN_STYLES: Record<PatternVariant, CSSProperties> = {
  "dashed-top-fade": {
    backgroundImage:
      "linear-gradient(to right, var(--grid-tint) 1px, transparent 1px), linear-gradient(to bottom, var(--grid-tint) 1px, transparent 1px)",
    backgroundSize: "22px 22px",
    maskImage:
      "repeating-linear-gradient(to right, black 0px, black 3px, transparent 3px, transparent 8px), repeating-linear-gradient(to bottom, black 0px, black 3px, transparent 3px, transparent 8px), radial-gradient(ellipse 80% 65% at 50% 0%, #000 58%, transparent 100%)",
    WebkitMaskImage:
      "repeating-linear-gradient(to right, black 0px, black 3px, transparent 3px, transparent 8px), repeating-linear-gradient(to bottom, black 0px, black 3px, transparent 3px, transparent 8px), radial-gradient(ellipse 80% 65% at 50% 0%, #000 58%, transparent 100%)",
    maskComposite: "intersect",
    WebkitMaskComposite: "source-in",
  },
  "top-fade-grid": {
    backgroundImage:
      "linear-gradient(to right, var(--grid-tint) 1px, transparent 1px), linear-gradient(to bottom, var(--grid-tint) 1px, transparent 1px)",
    backgroundSize: "24px 28px",
    maskImage: "radial-gradient(ellipse 75% 65% at 50% 0%, #000 55%, transparent 100%)",
    WebkitMaskImage: "radial-gradient(ellipse 75% 65% at 50% 0%, #000 55%, transparent 100%)",
  },
  "dual-accent-grid": {
    backgroundImage:
      "linear-gradient(to right, var(--grid-tint) 1px, transparent 1px), linear-gradient(to bottom, var(--grid-tint) 1px, transparent 1px), radial-gradient(circle 420px at 0% 40%, var(--glow), transparent), radial-gradient(circle 420px at 100% 40%, var(--glow), transparent)",
    backgroundSize: "64px 48px, 64px 48px, 100% 100%, 100% 100%",
  },
  "diagonal-cross": {
    backgroundImage:
      "linear-gradient(45deg, transparent 49%, var(--grid-tint) 49%, var(--grid-tint) 51%, transparent 51%), linear-gradient(-45deg, transparent 49%, var(--grid-tint) 49%, var(--grid-tint) 51%, transparent 51%)",
    backgroundSize: "28px 28px",
    maskImage: "radial-gradient(ellipse 72% 72% at 50% 50%, #000 45%, transparent 100%)",
    WebkitMaskImage: "radial-gradient(ellipse 72% 72% at 50% 50%, #000 45%, transparent 100%)",
  },
  "dot-matrix-fade": {
    backgroundImage:
      "radial-gradient(color-mix(in srgb, var(--accent) 26%, transparent) 1px, transparent 1.25px)",
    backgroundSize: "16px 16px",
    maskImage: "radial-gradient(ellipse 78% 72% at 50% 15%, #000 45%, transparent 100%)",
    WebkitMaskImage: "radial-gradient(ellipse 78% 72% at 50% 15%, #000 45%, transparent 100%)",
  },
};

/**
 * PatternCraft CSS pattern overlay adapted to PRISM's dynamic CSS tokens.
 */
export function PatternCraftSurface({
  variant = "dashed-top-fade",
  className = "",
  opacity = 0.9,
}: {
  variant?: PatternVariant;
  className?: string;
  opacity?: number;
}) {
  return (
    <div
      aria-hidden="true"
      className={`pointer-events-none absolute inset-0 z-0 ${className}`}
      style={{ ...PATTERN_STYLES[variant], opacity }}
    />
  );
}
