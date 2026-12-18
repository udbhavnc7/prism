import { useEffect, useRef, type CSSProperties, type MouseEventHandler, type ReactNode } from "react";
import { cn } from "../../lib/utils";

/**
 * ThreeUI LumenCta: sleek gradient-pill CTA with luminous specular rim and ring indicator.
 * Adapted from MengTo/threeui `lumen-cta` to track PRISM's dynamic CSS accent tokens.
 */
export function LumenCta({
  label,
  icon,
  variant = "primary",
  ring = true,
  disabled = false,
  type = "button",
  onClick,
  className,
  style,
}: {
  label: string;
  icon?: ReactNode;
  variant?: "primary" | "ghost";
  ring?: boolean;
  disabled?: boolean;
  type?: "button" | "submit" | "reset";
  onClick?: MouseEventHandler<HTMLButtonElement>;
  className?: string;
  style?: CSSProperties;
}) {
  return (
    <button
      type={type}
      disabled={disabled}
      onClick={onClick}
      style={style}
      className={cn(
        "lumen-pill group relative inline-flex h-[42px] cursor-pointer items-center gap-2.5 rounded-full px-6 text-[13.5px] font-semibold tracking-tight transition-all duration-200 disabled:cursor-not-allowed disabled:opacity-50",
        variant === "primary"
          ? "bg-[linear-gradient(115deg,var(--accent-strong)_0%,var(--accent)_52%,var(--accent-bright)_100%)] text-[var(--accent-ink)] shadow-[0_8px_24px_-6px_color-mix(in_srgb,var(--accent)_65%,transparent),inset_0_1px_0_rgb(255_255_255/32%)] hover:-translate-y-0.5 hover:brightness-110"
          : "border border-white/25 bg-white/10 text-white backdrop-blur-md hover:-translate-y-0.5 hover:bg-white/18",
        className,
      )}
    >
      {icon}
      <span>{label}</span>
      {ring && (
        <i
          aria-hidden="true"
          className="inline-block size-[7px] rounded-full border-[1.4px] border-current opacity-85 transition-transform duration-200 group-hover:scale-125"
        />
      )}
    </button>
  );
}

/**
 * ThreeUI ConstellationAccent: subtle particle-mesh constellation overlay for Studio headers.
 * Respects prefers-reduced-motion and pauses when hidden/offscreen.
 */
export function ConstellationAccent({ className }: { className?: string }) {
  const canvasRef = useRef<HTMLCanvasElement | null>(null);

  useEffect(() => {
    const canvas = canvasRef.current;
    if (!canvas) return;
    const ctx = canvas.getContext("2d");
    if (!ctx) return;

    const pref = window.matchMedia("(prefers-reduced-motion: reduce)");
    let raf = 0;
    let w = 0;
    let h = 0;

    const pts = Array.from({ length: 24 }, (_, i) => ({
      x: ((i * 73) % 100) / 100,
      y: ((i * 41 + 17) % 100) / 100,
      vx: (((i % 5) - 2) * 0.00018) || 0.00012,
      vy: ((((i + 2) % 5) - 2) * 0.00015) || -0.00011,
      r: 1.2 + (i % 3) * 0.55,
    }));

    const resize = () => {
      const rect = canvas.getBoundingClientRect();
      const dpr = Math.min(window.devicePixelRatio || 1, 2);
      w = Math.max(1, rect.width);
      h = Math.max(1, rect.height);
      canvas.width = Math.round(w * dpr);
      canvas.height = Math.round(h * dpr);
      ctx.setTransform(dpr, 0, 0, dpr, 0, 0);
    };

    const draw = () => {
      ctx.clearRect(0, 0, w, h);
      const accent = getComputedStyle(document.documentElement).getPropertyValue("--refraction").trim() || "#ffffff";
      ctx.fillStyle = accent;
      ctx.strokeStyle = accent;

      for (let i = 0; i < pts.length; i++) {
        const p = pts[i];
        if (!pref.matches && !document.hidden) {
          p.x = (p.x + p.vx + 1) % 1;
          p.y = (p.y + p.vy + 1) % 1;
        }
        const px = p.x * w;
        const py = p.y * h;
        ctx.globalAlpha = 0.45;
        ctx.beginPath();
        ctx.arc(px, py, p.r, 0, Math.PI * 2);
        ctx.fill();

        for (let j = i + 1; j < pts.length; j++) {
          const q = pts[j];
          const dx = px - q.x * w;
          const dy = py - q.y * h;
          const dist = Math.hypot(dx, dy);
          if (dist < 110) {
            ctx.globalAlpha = (1 - dist / 110) * 0.18;
            ctx.lineWidth = 0.8;
            ctx.beginPath();
            ctx.moveTo(px, py);
            ctx.lineTo(q.x * w, q.y * h);
            ctx.stroke();
          }
        }
      }
      ctx.globalAlpha = 1;
      if (!pref.matches && !document.hidden) {
        raf = requestAnimationFrame(draw);
      }
    };

    resize();
    draw();

    const ro = new ResizeObserver(resize);
    ro.observe(canvas);
    const onVis = () => {
      if (!document.hidden && !pref.matches && !raf) raf = requestAnimationFrame(draw);
    };
    document.addEventListener("visibilitychange", onVis);
    return () => {
      if (raf) cancelAnimationFrame(raf);
      ro.disconnect();
      document.removeEventListener("visibilitychange", onVis);
    };
  }, []);

  return (
    <canvas
      ref={canvasRef}
      aria-hidden="true"
      className={cn("pointer-events-none absolute inset-0 size-full opacity-75", className)}
    />
  );
}
