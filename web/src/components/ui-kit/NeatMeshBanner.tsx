import { useEffect, useRef, useState } from "react";
import { NeatGradient } from "@firecms/neat";

import { readCurrentThemeId, THEME_PALETTES } from "./themePalettes";
import type { ThemeId } from "../../theme";

interface Props {
  className?: string;
  speed?: number;
  opacity?: number;
  variant?: "banner" | "hero";
}

/**
 * Hardware-accelerated WebGL mesh gradient powered by @firecms/neat.
 * Automatically tracks PRISM's 14 themes, pauses offscreen / under reduced-motion,
 * and cleans up its WebGL context on unmount.
 */
export function NeatMeshBanner({
  className = "",
  speed = 2.6,
  opacity = 0.88,
  variant = "banner",
}: Props) {
  const canvasRef = useRef<HTMLCanvasElement | null>(null);
  const hostRef = useRef<HTMLDivElement | null>(null);
  const neatRef = useRef<NeatGradient | null>(null);
  const [themeId, setThemeId] = useState<ThemeId>(() => readCurrentThemeId());
  const [active, setActive] = useState(true);
  const [failed, setFailed] = useState(false);

  useEffect(() => {
    const onTheme = (e: Event) => {
      const detail = (e as CustomEvent<ThemeId>).detail;
      setThemeId(detail ?? readCurrentThemeId());
    };
    window.addEventListener("prism-theme-change", onTheme);
    return () => window.removeEventListener("prism-theme-change", onTheme);
  }, []);

  useEffect(() => {
    const host = hostRef.current;
    if (!host) return;
    const motion = window.matchMedia("(prefers-reduced-motion: reduce)");
    let inView = true;

    const sync = () => setActive(inView && !motion.matches && !document.hidden);
    sync();

    const io =
      typeof IntersectionObserver !== "undefined"
        ? new IntersectionObserver(
            ([entry]) => {
              inView = entry?.isIntersecting ?? true;
              sync();
            },
            { rootMargin: "100px" },
          )
        : null;
    io?.observe(host);
    motion.addEventListener("change", sync);
    document.addEventListener("visibilitychange", sync);
    return () => {
      io?.disconnect();
      motion.removeEventListener("change", sync);
      document.removeEventListener("visibilitychange", sync);
    };
  }, []);

  useEffect(() => {
    const canvas = canvasRef.current;
    if (!canvas || failed) return;

    const palette = THEME_PALETTES[themeId].neat;
    try {
      const gradient = new NeatGradient({
        ref: canvas,
        colors: palette.colors,
        speed: active ? speed : 0,
        horizontalPressure: 3,
        verticalPressure: 4,
        waveFrequencyX: 2,
        waveFrequencyY: 3,
        waveAmplitude: variant === "hero" ? 5 : 4,
        shadows: palette.shadows,
        highlights: palette.highlights,
        colorBlending: 7,
        colorSaturation: 1,
        colorBrightness: 1,
        backgroundColor: palette.backgroundColor,
        backgroundAlpha: 1,
        grainIntensity: 0,
        flowEnabled: true,
        resolution: 0.55,
        renderScale: 0.75,
        cameraLock: true,
      });
      neatRef.current = gradient;
      return () => {
        gradient.destroy();
        neatRef.current = null;
      };
    } catch {
      setFailed(true);
      return undefined;
    }
    // Re-create only on mount/failure; live theme/speed updates happen cleanly below.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [failed, variant]);

  useEffect(() => {
    const g = neatRef.current;
    if (!g) return;
    const palette = THEME_PALETTES[themeId].neat;
    g.colors = palette.colors;
    if (palette.backgroundColor) g.backgroundColor = palette.backgroundColor;
    g.shadows = palette.shadows ?? 2;
    g.highlights = palette.highlights ?? 5;
  }, [themeId]);

  useEffect(() => {
    const g = neatRef.current;
    if (!g) return;
    g.speed = active ? speed : 0;
  }, [active, speed]);

  return (
    <div
      ref={hostRef}
      aria-hidden="true"
      className={`pointer-events-none absolute inset-0 overflow-hidden ${className}`}
      style={{ opacity }}
    >
      {failed ? (
        <div
          className="absolute inset-0"
          style={{
            background:
              "radial-gradient(ellipse at 70% 35%, color-mix(in srgb, var(--accent) 42%, transparent), transparent 68%), var(--hero-ground)",
          }}
        />
      ) : (
        <canvas ref={canvasRef} className="block size-full" />
      )}
    </div>
  );
}
