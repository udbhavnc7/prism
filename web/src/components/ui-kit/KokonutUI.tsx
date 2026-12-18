import {
  type ButtonHTMLAttributes,
  type FocusEvent,
  type KeyboardEvent,
  type PointerEvent as ReactPointerEvent,
  type ReactNode,
  useEffect,
  useId,
  useRef,
  useState,
} from "react";
import {
  AnimatePresence,
  type AnimationPlaybackControls,
  MotionConfig,
  animate,
  motion,
  useMotionValue,
  useReducedMotion,
  useTransform,
} from "framer-motion";
import { Trash2 } from "lucide-react";
import { cn } from "../../lib/utils";

/* 1. Kokonut UI SmoothTabs ------------------------------------------------ */

export interface SmoothTabItem {
  id: string;
  label: string;
  icon?: ReactNode;
}

export function SmoothTabs({
  items,
  value,
  onChange,
  ariaLabel,
  className,
  compact = false,
}: {
  items: SmoothTabItem[];
  value: string;
  onChange: (id: string) => void;
  ariaLabel?: string;
  className?: string;
  compact?: boolean;
}) {
  const uid = useId();
  const reduced = useReducedMotion();
  const btnRefs = useRef<Record<string, HTMLButtonElement | null>>({});

  function handleKeyDown(e: KeyboardEvent<HTMLButtonElement>, idx: number) {
    if (e.key !== "ArrowLeft" && e.key !== "ArrowRight") return;
    e.preventDefault();
    const dir = e.key === "ArrowRight" ? 1 : -1;
    const nextIdx = (idx + dir + items.length) % items.length;
    const next = items[nextIdx];
    if (next) {
      onChange(next.id);
      requestAnimationFrame(() => btnRefs.current[next.id]?.focus());
    }
  }

  return (
    <div
      role="tablist"
      aria-label={ariaLabel}
      className={cn(
        "relative inline-flex flex-wrap items-center gap-1 rounded-xl border p-1",
        "border-[var(--line)] bg-[var(--panel-raised)]",
        className,
      )}
    >
      {items.map((item, idx) => {
        const active = item.id === value;
        return (
          <button
            key={item.id}
            ref={(el) => {
              btnRefs.current[item.id] = el;
            }}
            type="button"
            role="tab"
            aria-selected={active}
            tabIndex={active ? 0 : -1}
            onClick={() => onChange(item.id)}
            onKeyDown={(e) => handleKeyDown(e, idx)}
            className={cn(
              "relative z-10 inline-flex cursor-pointer items-center gap-1.5 rounded-lg font-medium transition-colors",
              compact ? "px-2.5 py-1 text-[11.5px]" : "px-3 py-1.5 text-[12.5px]",
              active ? "text-[var(--accent-ink)]" : "text-[var(--muted)] hover:text-[var(--ink)]",
            )}
          >
            {active && (
              <motion.span
                layoutId={`${uid}-pill`}
                transition={
                  reduced
                    ? { duration: 0 }
                    : { type: "spring", stiffness: 460, damping: 36 }
                }
                className="absolute inset-0 -z-10 rounded-lg bg-[var(--accent)] shadow-sm"
              />
            )}
            {item.icon}
            <span>{item.label}</span>
          </button>
        );
      })}
    </div>
  );
}

/* 2. Kokonut UI AttractButton (Magnetic Filings Field) -------------------- */

interface Filing {
  x: number;
  y: number;
  restX: number;
  restY: number;
  inX: number;
  inY: number;
  t: number;
  fade: number;
  len: number;
  theta: number;
  omega: number;
  near: number;
}

const hash = (x: number, y: number, seed: number) => {
  const s = Math.sin(x * 127.1 + y * 311.7 + seed * 74.7) * 43_758.5453;
  return s - Math.floor(s);
};

const smoothstep = (a: number, b: number, v: number) => {
  const k = Math.min(1, Math.max(0, (v - a) / (b - a)));
  return k * k * (3 - 2 * k);
};

const lineDelta = (target: number, current: number) => {
  const half = Math.PI / 2;
  const d = (target - current + half) % Math.PI;
  return (d < 0 ? d + Math.PI : d) - half;
};

export interface AttractButtonProps extends ButtonHTMLAttributes<HTMLButtonElement> {
  density?: number;
  radius?: number;
  containerClassName?: string;
}

export function AttractButton({
  className,
  containerClassName,
  children,
  density = 1,
  radius = 48,
  disabled,
  onFocus,
  onBlur,
  ...props
}: AttractButtonProps) {
  const wrapperRef = useRef<HTMLDivElement>(null);
  const canvasRef = useRef<HTMLCanvasElement>(null);
  const focusFnRef = useRef<((on: boolean) => void) | null>(null);
  const disabledRef = useRef(Boolean(disabled));
  disabledRef.current = Boolean(disabled);

  useEffect(() => {
    const wrapper = wrapperRef.current;
    const canvas = canvasRef.current;
    const ctx = canvas?.getContext("2d");
    if (!wrapper || !canvas || !ctx) return;

    const motionQuery = window.matchMedia("(prefers-reduced-motion: reduce)");
    const spacing = 12 / Math.max(0.25, density);

    let filings: Filing[] = [];
    let width = 0;
    let height = 0;
    let box = { left: 0, top: 0, right: 0, bottom: 0, cx: 0, cy: 0 };
    let ink = "#8f6226";
    let raf = 0;
    let last = 0;
    let focused = false;
    let hovered = false;
    let presence = 0;
    let pull = 0;

    const readInk = () => {
      ink = getComputedStyle(document.documentElement).getPropertyValue("--accent").trim() || "#8f6226";
    };

    const seed = () => {
      const rect = wrapper.getBoundingClientRect();
      width = Math.round(rect.width + radius * 2);
      height = Math.round(rect.height + radius * 2);
      const dpr = Math.min(window.devicePixelRatio || 1, 2);
      canvas.width = Math.max(1, Math.round(width * dpr));
      canvas.height = Math.max(1, Math.round(height * dpr));
      canvas.style.width = `${width}px`;
      canvas.style.height = `${height}px`;
      ctx.setTransform(dpr, 0, 0, dpr, 0, 0);

      box = {
        left: radius,
        top: radius,
        right: width - radius,
        bottom: height - radius,
        cx: width / 2,
        cy: height / 2,
      };
      filings = [];
      for (let gx = spacing / 2; gx < width; gx += spacing) {
        for (let gy = spacing / 2; gy < height; gy += spacing) {
          const x = gx + (hash(gx, gy, 1) - 0.5) * spacing * 0.55;
          const y = gy + (hash(gx, gy, 2) - 0.5) * spacing * 0.55;
          const dx = Math.max(box.left - x, 0, x - box.right);
          const dy = Math.max(box.top - y, 0, y - box.bottom);
          const dist = Math.hypot(dx, dy);
          if (dist < 4 || dist > radius) continue;
          const angle = hash(gx, gy, 3) * Math.PI;
          const lenToCenter = Math.hypot(box.cx - x, box.cy - y) || 1;
          filings.push({
            x,
            y,
            restX: Math.cos(angle * 2),
            restY: Math.sin(angle * 2),
            inX: (box.cx - x) / lenToCenter,
            inY: (box.cy - y) / lenToCenter,
            t: dist / radius,
            fade: 1 - smoothstep(0.65, 1, dist / radius),
            len: 5.5 + hash(gx, gy, 4) * 2.5,
            theta: angle,
            omega: 0,
            near: 0,
          });
        }
      }
    };

    const draw = () => {
      ctx.clearRect(0, 0, width, height);
      ctx.strokeStyle = ink;
      ctx.lineWidth = 1.2;
      ctx.lineCap = "round";
      for (const f of filings) {
        const alpha = f.fade * (0.22 + 0.55 * f.near * pull);
        if (alpha <= 0.02) continue;
        ctx.globalAlpha = alpha;
        const c = Math.cos(f.theta) * f.len * 0.5;
        const s = Math.sin(f.theta) * f.len * 0.5;
        ctx.beginPath();
        ctx.moveTo(f.x - c, f.y - s);
        ctx.lineTo(f.x + c, f.y + s);
        ctx.stroke();
      }
      ctx.globalAlpha = 1;
    };

    const tick = (now: number) => {
      const dt = Math.min(0.05, (now - (last || now)) / 1000);
      last = now;
      const active = !disabledRef.current && (hovered || focused);
      presence += ((active ? 1 : 0) - presence) * (1 - Math.exp(-dt / 0.08));
      pull += ((active ? 1 : 0) - pull) * (1 - Math.exp(-dt / 0.1));

      let settled = true;
      for (const f of filings) {
        const targetNear = active ? Math.max(0, 1 - f.t * 0.85) : 0;
        f.near += (targetNear - f.near) * 0.16;
        const goal = active
          ? Math.atan2(f.inY, f.inX)
          : Math.atan2(f.restY, f.restX) * 0.5;
        const err = lineDelta(goal, f.theta);
        const accel = 220 * err - 20 * f.omega;
        f.omega += accel * dt;
        f.theta += f.omega * dt;
        if (Math.abs(err) > 0.005 || Math.abs(f.omega) > 0.01) settled = false;
      }
      draw();
      if (!settled || presence > 0.01 || active) {
        raf = requestAnimationFrame(tick);
      } else {
        raf = 0;
        last = 0;
      }
    };

    const wake = () => {
      if (motionQuery.matches) return;
      if (!raf) raf = requestAnimationFrame(tick);
    };

    focusFnRef.current = (on: boolean) => {
      focused = on;
      wake();
    };

    const onEnter = () => {
      hovered = true;
      wake();
    };
    const onLeave = () => {
      hovered = false;
      wake();
    };

    readInk();
    seed();
    if (!motionQuery.matches) draw();

    const ro = new ResizeObserver(seed);
    ro.observe(wrapper);
    wrapper.addEventListener("pointerenter", onEnter);
    wrapper.addEventListener("pointerleave", onLeave);
    window.addEventListener("prism-theme-change", readInk);

    return () => {
      if (raf) cancelAnimationFrame(raf);
      ro.disconnect();
      wrapper.removeEventListener("pointerenter", onEnter);
      wrapper.removeEventListener("pointerleave", onLeave);
      window.removeEventListener("prism-theme-change", readInk);
    };
  }, [density, radius]);

  return (
    <div ref={wrapperRef} className={cn("relative inline-flex items-center justify-center", containerClassName)}>
      <canvas
        ref={canvasRef}
        aria-hidden="true"
        className="pointer-events-none absolute top-1/2 left-1/2 -translate-x-1/2 -translate-y-1/2"
      />
      <button
        type="button"
        disabled={disabled}
        onFocus={(e: FocusEvent<HTMLButtonElement>) => {
          focusFnRef.current?.(true);
          onFocus?.(e);
        }}
        onBlur={(e: FocusEvent<HTMLButtonElement>) => {
          focusFnRef.current?.(false);
          onBlur?.(e);
        }}
        className={cn("btn btn--primary relative z-10", className)}
        {...props}
      >
        {children}
      </button>
    </div>
  );
}

/* 3. Kokonut UI HoldButton (Press & Hold Safety Confirm) ------------------ */

export function HoldButton({
  className,
  holdDuration = 1100,
  idleLabel = "Hold to purge",
  holdingLabel = "Keep holding…",
  completeLabel = "Purged",
  onHoldComplete,
  disabled,
  ...props
}: Omit<ButtonHTMLAttributes<HTMLButtonElement>, "children"> & {
  holdDuration?: number;
  idleLabel?: string;
  holdingLabel?: string;
  completeLabel?: string;
  onHoldComplete: () => void;
}) {
  const [phase, setPhase] = useState<"idle" | "holding" | "complete">("idle");
  const phaseRef = useRef<"idle" | "holding" | "complete">("idle");
  const progress = useMotionValue(0);
  const animRef = useRef<AnimationPlaybackControls | null>(null);
  const callbackRef = useRef(onHoldComplete);
  const reduced = useReducedMotion();
  const clipPath = useTransform(progress, (p) => `inset(0 ${(1 - p) * 100}% 0 0)`);

  callbackRef.current = onHoldComplete;

  useEffect(() => () => animRef.current?.stop(), []);

  function startHold() {
    if (phaseRef.current !== "idle" || disabled) return;
    phaseRef.current = "holding";
    setPhase("holding");
    animRef.current?.stop();
    const remaining = (1 - progress.get()) * holdDuration;
    animRef.current = animate(progress, 1, {
      duration: reduced ? 0.05 : remaining / 1000,
      ease: "linear",
      onComplete: () => {
        if (phaseRef.current === "holding") {
          phaseRef.current = "complete";
          setPhase("complete");
          callbackRef.current();
          window.setTimeout(() => {
            progress.set(0);
            phaseRef.current = "idle";
            setPhase("idle");
          }, 1500);
        }
      },
    });
  }

  function endHold() {
    if (phaseRef.current !== "holding") return;
    phaseRef.current = "idle";
    setPhase("idle");
    animRef.current?.stop();
    animRef.current = animate(progress, 0, {
      duration: reduced ? 0 : progress.get() * 0.28,
      ease: [0.23, 1, 0.32, 1],
    });
  }

  return (
    <MotionConfig reducedMotion="user">
      <button
        type="button"
        disabled={disabled}
        onPointerDown={(e: ReactPointerEvent<HTMLButtonElement>) => {
          if (e.button !== 0) return;
          if (e.currentTarget.hasPointerCapture(e.pointerId)) {
            e.currentTarget.releasePointerCapture(e.pointerId);
          }
          startHold();
        }}
        onPointerUp={endHold}
        onPointerLeave={endHold}
        onPointerCancel={endHold}
        onBlur={endHold}
        onKeyDown={(e) => {
          if ((e.key === " " || e.key === "Enter") && !e.repeat) {
            e.preventDefault();
            startHold();
          }
        }}
        onKeyUp={(e) => {
          if (e.key === " " || e.key === "Enter") endHold();
        }}
        className={cn(
          "btn btn--danger btn--small relative overflow-hidden select-none touch-none",
          phase === "complete" && "!bg-[var(--err)] !text-white !border-[var(--err)]",
          className,
        )}
        {...props}
      >
        <motion.span
          aria-hidden="true"
          className="pointer-events-none absolute inset-0 bg-[var(--err)] opacity-25"
          style={{ clipPath }}
        />
        <span className="relative z-10 inline-flex items-center gap-1.5">
          <Trash2 size={13} aria-hidden="true" />
          <span>
            {phase === "holding" ? holdingLabel : phase === "complete" ? completeLabel : idleLabel}
          </span>
        </span>
      </button>
    </MotionConfig>
  );
}

/* 4. Kokonut UI AILoadingState (Live Telemetry Step Timeline) ----------- */

export interface AgentStep {
  id: string;
  label: string;
  status: "pending" | "running" | "done" | "error";
  detail?: string;
}

export function AILoadingState({
  steps,
  className,
}: {
  steps: AgentStep[];
  className?: string;
}) {
  return (
    <div
      className={cn(
        "mt-2 rounded-xl border border-[var(--line)] bg-[var(--panel-raised)] p-3",
        className,
      )}
    >
      <ul className="m-0 flex list-none flex-col gap-1.5 p-0">
        {steps.map((step) => (
          <li key={step.id} className="flex items-center gap-2 text-xs">
            <span className="flex size-4 shrink-0 items-center justify-center">
              <AnimatePresence mode="popLayout" initial={false}>
                <motion.span
                  key={step.status}
                  initial={{ opacity: 0, scale: 0.85 }}
                  animate={{ opacity: 1, scale: 1 }}
                  exit={{ opacity: 0, scale: 0.85 }}
                  transition={{ duration: 0.16 }}
                  className="inline-flex items-center justify-center"
                >
                  {step.status === "pending" && (
                    <span className="size-1.5 rounded-full bg-[var(--muted)] opacity-50" />
                  )}
                  {step.status === "running" && (
                    <span className="size-3 animate-spin rounded-full border-2 border-[var(--line)] border-t-[var(--accent)]" />
                  )}
                  {step.status === "done" && (
                    <span className="text-[var(--ok)] font-bold" aria-hidden="true">✓</span>
                  )}
                  {step.status === "error" && (
                    <span className="text-[var(--err)] font-bold" aria-hidden="true">×</span>
                  )}
                </motion.span>
              </AnimatePresence>
            </span>
            <span
              className={cn(
                "font-medium",
                step.status === "done"
                  ? "text-[var(--ink)]"
                  : step.status === "running"
                    ? "text-[var(--accent)]"
                    : step.status === "error"
                      ? "text-[var(--err)]"
                      : "text-[var(--muted)]",
              )}
            >
              {step.label}
            </span>
            {step.detail && (
              <span className="ml-auto font-mono text-[11px] text-[var(--muted)]">
                {step.detail}
              </span>
            )}
          </li>
        ))}
      </ul>
    </div>
  );
}
