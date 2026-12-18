import {
  cloneElement,
  useEffect,
  useRef,
  useState,
  type CSSProperties,
  type ReactElement,
  type Ref,
} from "react";
import { motion, useInView, useMotionValue, useReducedMotion, useSpring } from "framer-motion";
import { cn } from "../../lib/utils";
import { readCurrentThemeId, THEME_PALETTES } from "./themePalettes";
import type { ThemeId } from "../../theme";

/**
 * Craftwork / MagicUI BorderBeam: animated perimeter light beam around featured cards.
 */
export function BorderBeam({
  size = 90,
  duration = 8,
  delay = 0,
  borderWidth = 1.5,
  className,
}: {
  size?: number;
  duration?: number;
  delay?: number;
  borderWidth?: number;
  className?: string;
}) {
  const reduced = useReducedMotion();
  const [themeId, setThemeId] = useState<ThemeId>(() => readCurrentThemeId());

  useEffect(() => {
    const onTheme = (e: Event) => {
      setThemeId((e as CustomEvent<ThemeId>).detail ?? readCurrentThemeId());
    };
    window.addEventListener("prism-theme-change", onTheme);
    return () => window.removeEventListener("prism-theme-change", onTheme);
  }, []);

  if (reduced) return null;
  const [colorFrom, colorTo] = THEME_PALETTES[themeId].beam;

  return (
    <div
      aria-hidden="true"
      className="pointer-events-none absolute inset-0 z-10 rounded-[inherit] border border-transparent [mask-clip:padding-box,border-box] mask-intersect mask-[linear-gradient(transparent,transparent),linear-gradient(#000,#000)]"
      style={{ borderWidth: `${borderWidth}px` }}
    >
      <motion.div
        className={cn("absolute aspect-square", className)}
        style={{
          width: size,
          offsetPath: `rect(0 auto auto 0 round ${size}px)`,
          background: `linear-gradient(to left, ${colorFrom}, ${colorTo}, transparent)`,
        }}
        initial={{ offsetDistance: "0%" }}
        animate={{ offsetDistance: ["0%", "100%"] }}
        transition={{ repeat: Infinity, ease: "linear", duration, delay: -delay }}
      />
    </div>
  );
}

/**
 * Craftwork / MagicUI ShineBorder: luminous perimeter glow for highlighted panels.
 */
export function ShineBorder({
  borderWidth = 1.5,
  duration = 14,
  className,
}: {
  borderWidth?: number;
  duration?: number;
  className?: string;
}) {
  const [themeId, setThemeId] = useState<ThemeId>(() => readCurrentThemeId());
  useEffect(() => {
    const onTheme = (e: Event) => {
      setThemeId((e as CustomEvent<ThemeId>).detail ?? readCurrentThemeId());
    };
    window.addEventListener("prism-theme-change", onTheme);
    return () => window.removeEventListener("prism-theme-change", onTheme);
  }, []);

  const [c1, c2] = THEME_PALETTES[themeId].beam;
  return (
    <div
      aria-hidden="true"
      style={
        {
          "--border-width": `${borderWidth}px`,
          "--duration": `${duration}s`,
          backgroundImage: `radial-gradient(transparent, transparent, ${c1}, ${c2}, transparent, transparent)`,
          backgroundSize: "300% 300%",
          mask: "linear-gradient(#fff 0 0) content-box, linear-gradient(#fff 0 0)",
          WebkitMask: "linear-gradient(#fff 0 0) content-box, linear-gradient(#fff 0 0)",
          WebkitMaskComposite: "xor",
          maskComposite: "exclude",
          padding: "var(--border-width)",
        } as CSSProperties
      }
      className={cn(
        "motion-safe:animate-shine pointer-events-none absolute inset-0 size-full rounded-[inherit] will-change-[background-position]",
        className,
      )}
    />
  );
}

/**
 * Craftwork / MagicUI NumberTicker: spring-animated tabular metric counter.
 */
export function NumberTicker({
  value,
  decimalPlaces = 0,
  prefix = "",
  suffix = "",
  className,
}: {
  value: number;
  decimalPlaces?: number;
  prefix?: string;
  suffix?: string;
  className?: string;
}) {
  const ref = useRef<HTMLSpanElement>(null);
  const reduced = useReducedMotion();
  const motionValue = useMotionValue(reduced ? value : 0);
  const springValue = useSpring(motionValue, { damping: 42, stiffness: 120 });
  const isInView = useInView(ref, { once: true, margin: "0px" });

  useEffect(() => {
    if (reduced) {
      if (ref.current) {
        ref.current.textContent =
          prefix +
          Intl.NumberFormat("en-US", {
            minimumFractionDigits: decimalPlaces,
            maximumFractionDigits: decimalPlaces,
          }).format(value) +
          suffix;
      }
      return;
    }
    if (isInView) {
      motionValue.set(value);
    }
  }, [isInView, motionValue, value, reduced, decimalPlaces, prefix, suffix]);

  useEffect(() => {
    if (reduced) return;
    return springValue.on("change", (latest) => {
      if (ref.current) {
        ref.current.textContent =
          prefix +
          Intl.NumberFormat("en-US", {
            minimumFractionDigits: decimalPlaces,
            maximumFractionDigits: decimalPlaces,
          }).format(Number(latest.toFixed(decimalPlaces))) +
          suffix;
      }
    });
  }, [springValue, decimalPlaces, prefix, suffix, reduced]);

  const formatted =
    prefix +
    Intl.NumberFormat("en-US", {
      minimumFractionDigits: decimalPlaces,
      maximumFractionDigits: decimalPlaces,
    }).format(value) +
    suffix;

  return (
    <span ref={ref} className={cn("tabular-nums", className)}>
      {formatted}
    </span>
  );
}

/**
 * Craftwork / SmoothUI GlowHoverGrid: cursor-tracked radial glow mask over card grids.
 */
export interface GlowGridItem {
  id: string;
  element: ReactElement;
}

export function GlowHoverGrid({
  items,
  className = "",
  maskSize = 360,
}: {
  items: GlowGridItem[];
  className?: string;
  maskSize?: number;
}) {
  const containerRef = useRef<HTMLDivElement>(null);
  const overlayRef = useRef<HTMLDivElement>(null);
  const itemRefs = useRef<(HTMLElement | null)[]>([]);
  const overlayItemRefs = useRef<(HTMLElement | null)[]>([]);
  const [pointer, setPointer] = useState({ x: 0, y: 0, opacity: 0 });
  const reduced = useReducedMotion();

  useEffect(() => {
    const container = containerRef.current;
    if (!container || reduced) return;

    const onMove = (e: PointerEvent) => {
      const rect = container.getBoundingClientRect();
      setPointer({ x: e.clientX - rect.left, y: e.clientY - rect.top, opacity: 1 });
    };
    const onLeave = () => setPointer((p) => ({ ...p, opacity: 0 }));

    container.addEventListener("pointermove", onMove);
    container.addEventListener("pointerleave", onLeave);
    return () => {
      container.removeEventListener("pointermove", onMove);
      container.removeEventListener("pointerleave", onLeave);
    };
  }, [reduced]);

  useEffect(() => {
    if (reduced || !overlayRef.current || !containerRef.current) return;

    const sync = () => {
      const container = containerRef.current;
      if (!container) return;
      const cRect = container.getBoundingClientRect();
      itemRefs.current.forEach((el, idx) => {
        const cloneEl = overlayItemRefs.current[idx];
        if (!el || !cloneEl) return;
        const r = el.getBoundingClientRect();
        cloneEl.style.position = "absolute";
        cloneEl.style.left = `${r.left - cRect.left}px`;
        cloneEl.style.top = `${r.top - cRect.top}px`;
        cloneEl.style.width = `${r.width}px`;
        cloneEl.style.height = `${r.height}px`;
      });
    };

    const observers: ResizeObserver[] = [];
    for (const el of itemRefs.current) {
      if (!el) continue;
      const ro = new ResizeObserver(sync);
      ro.observe(el);
      observers.push(ro);
    }
    sync();
    window.addEventListener("resize", sync);
    return () => {
      observers.forEach((o) => o.disconnect());
      window.removeEventListener("resize", sync);
    };
  }, [items, reduced]);

  return (
    <div ref={containerRef} className={cn("relative", className)}>
      <div className="contents">
        {items.map((item, index) =>
          cloneElement(item.element, {
            key: item.id,
            ref: (el: HTMLElement | null) => {
              itemRefs.current[index] = el;
              const existing = (item.element.props as { ref?: Ref<HTMLElement> })?.ref;
              if (typeof existing === "function") existing(el);
              else if (existing && typeof existing === "object") {
                (existing as { current: HTMLElement | null }).current = el;
              }
            },
          } as Record<string, unknown>),
        )}
      </div>

      {!reduced && (
        <div
          ref={overlayRef}
          aria-hidden="true"
          className="pointer-events-none absolute inset-0 select-none"
          style={{
            opacity: pointer.opacity,
            maskImage: `radial-gradient(${maskSize}px ${maskSize}px at ${pointer.x}px ${pointer.y}px, #000 1%, transparent 55%)`,
            WebkitMaskImage: `radial-gradient(${maskSize}px ${maskSize}px at ${pointer.x}px ${pointer.y}px, #000 1%, transparent 55%)`,
            transition: "opacity 180ms ease",
          }}
        >
          {items.map((item, index) => {
            const p = item.element.props as { className?: string; style?: CSSProperties };
            return cloneElement(item.element, {
              key: `glow-${item.id}`,
              className: cn(p.className, "glow-overlay-card"),
              style: {
                ...(p.style ?? {}),
                borderColor: "var(--accent)",
                backgroundColor: "color-mix(in srgb, var(--accent) 11%, var(--panel-raised))",
                boxShadow: "0 0 0 1px inset var(--accent), 0 0 24px color-mix(in srgb, var(--accent) 22%, transparent)",
              },
              ref: (el: HTMLElement | null) => {
                overlayItemRefs.current[index] = el;
              },
            } as Record<string, unknown>);
          })}
        </div>
      )}
    </div>
  );
}
