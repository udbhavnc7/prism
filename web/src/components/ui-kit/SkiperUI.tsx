import type { ReactNode } from "react";
import { motion, useReducedMotion } from "framer-motion";
import { ArrowUpRight } from "lucide-react";
import { cn } from "../../lib/utils";

/**
 * Skiper UI (skiper40) KineticLink: smooth origin-shifting underline + diagonal arrow reveal.
 */
export function KineticLink({
  href,
  download,
  onClick,
  children,
  className,
}: {
  href?: string;
  download?: string | boolean;
  onClick?: () => void;
  children: ReactNode;
  className?: string;
}) {
  const classes = cn(
    "group relative inline-flex items-center gap-1 text-[12px] font-semibold text-[var(--accent)] no-underline",
    "before:pointer-events-none before:absolute before:-bottom-0.5 before:left-0 before:h-[1.5px] before:w-full before:bg-current before:content-['']",
    "before:origin-right before:scale-x-0 before:transition-transform before:duration-300 hover:before:origin-left hover:before:scale-x-100",
    className,
  );

  const arrow = (
    <ArrowUpRight
      size={13}
      aria-hidden="true"
      className="translate-y-0.5 opacity-60 transition-all duration-300 group-hover:translate-x-0.5 group-hover:-translate-y-0.5 group-hover:opacity-100"
    />
  );

  if (href) {
    return (
      <a href={href} download={download} className={classes}>
        <span>{children}</span>
        {arrow}
      </a>
    );
  }
  return (
    <button type="button" onClick={onClick} className={cn(classes, "border-0 bg-transparent p-0 cursor-pointer")}>
      <span>{children}</span>
      {arrow}
    </button>
  );
}

/**
 * Skiper UI (skiper26) ViewTransition theme reveal.
 * Smoothly expands a radial circle from the top-right controls when switching themes,
 * falling back cleanly if View Transitions API is unavailable or reduced-motion is active.
 */
const TRANSITION_STYLE_ID = "prism-skiper-theme-transition";

export function triggerThemeViewTransition(applyFn: () => void): void {
  const reduced = window.matchMedia("(prefers-reduced-motion: reduce)").matches;
  const doc = document as Document & {
    startViewTransition?: (cb: () => void) => void;
  };
  if (reduced || typeof doc.startViewTransition !== "function") {
    applyFn();
    return;
  }

  let styleEl = document.getElementById(TRANSITION_STYLE_ID) as HTMLStyleElement | null;
  if (!styleEl) {
    styleEl = document.createElement("style");
    styleEl.id = TRANSITION_STYLE_ID;
    document.head.appendChild(styleEl);
  }
  styleEl.textContent = `
    ::view-transition-group(root) { animation-duration: 0.52s; animation-timing-function: cubic-bezier(0.22, 1, 0.36, 1); }
    ::view-transition-old(root) { animation: none; z-index: -1; }
    ::view-transition-new(root) { animation-name: prism-theme-circle-reveal; }
    @keyframes prism-theme-circle-reveal {
      from { clip-path: circle(0% at 92% 4%); }
      to { clip-path: circle(150% at 92% 4%); }
    }
  `;

  try {
    doc.startViewTransition(() => {
      applyFn();
    });
  } catch {
    applyFn();
  }
}

/**
 * Skiper UI (skiper16 / skiper52) MotionRevealCard: spring entrance + subtle tactile lift.
 */
export function MotionRevealCard({
  children,
  className,
  delay = 0,
}: {
  children: ReactNode;
  className?: string;
  delay?: number;
}) {
  const reduced = useReducedMotion();
  return (
    <motion.div
      initial={reduced ? undefined : { opacity: 0, y: 10 }}
      animate={reduced ? undefined : { opacity: 1, y: 0 }}
      transition={reduced ? undefined : { duration: 0.32, delay, ease: [0.22, 1, 0.36, 1] }}
      className={className}
    >
      {children}
    </motion.div>
  );
}
