import { Component, Suspense, useEffect, useState, type ReactNode } from "react";
import { ShaderGradient, ShaderGradientCanvas } from "@shadergradient/react";

import { RibbonFieldBackground } from "../../vendor/threeui/RibbonFieldBackground";
import { NeatMeshBanner } from "./NeatMeshBanner";
import {
  loadSavedBackdropEngine,
  readCurrentThemeId,
  THEME_PALETTES,
  type BackdropEngine,
} from "./themePalettes";
import type { ThemeId } from "../../theme";

interface BoundaryProps {
  fallback: ReactNode;
  children: ReactNode;
}
interface BoundaryState {
  hasError: boolean;
}

class WebGLErrorBoundary extends Component<BoundaryProps, BoundaryState> {
  state: BoundaryState = { hasError: false };
  static getDerivedStateFromError(): BoundaryState {
    return { hasError: true };
  }
  render() {
    if (this.state.hasError) return this.props.fallback;
    return this.props.children;
  }
}

/**
 * Theme-reactive 3D backdrop combining @shadergradient/react, @firecms/neat,
 * and ThreeUI RibbonFieldBackground. Respects prefers-reduced-motion & visibility.
 */
export function ShaderHeroBackdrop() {
  const [engine, setEngine] = useState<BackdropEngine>(() => loadSavedBackdropEngine());
  const [themeId, setThemeId] = useState<ThemeId>(() => readCurrentThemeId());
  const [animate, setAnimate] = useState(false);

  useEffect(() => {
    const pref = window.matchMedia("(prefers-reduced-motion: reduce)");
    const syncMotion = () => setAnimate(!pref.matches && !document.hidden);
    syncMotion();

    const onTheme = (e: Event) => {
      const detail = (e as CustomEvent<ThemeId>).detail;
      setThemeId(detail ?? readCurrentThemeId());
    };
    const onEngine = (e: Event) => {
      const detail = (e as CustomEvent<BackdropEngine>).detail;
      if (detail) setEngine(detail);
    };

    pref.addEventListener("change", syncMotion);
    document.addEventListener("visibilitychange", syncMotion);
    window.addEventListener("prism-theme-change", onTheme);
    window.addEventListener("prism-backdrop-change", onEngine);
    return () => {
      pref.removeEventListener("change", syncMotion);
      document.removeEventListener("visibilitychange", syncMotion);
      window.removeEventListener("prism-theme-change", onTheme);
      window.removeEventListener("prism-backdrop-change", onEngine);
    };
  }, []);

  const palette = THEME_PALETTES[themeId].shader;
  const fallbackLayer = (
    <>
      {animate && <RibbonFieldBackground speed={0.35} pointerAmount={0} />}
    </>
  );

  return (
    <div className="prism-shader-layer" aria-hidden="true">
      {engine === "shadergradient" ? (
        <WebGLErrorBoundary fallback={fallbackLayer}>
          <Suspense fallback={fallbackLayer}>
            <ShaderGradientCanvas
              style={{ position: "absolute", inset: 0, width: "100%", height: "100%" }}
              pixelDensity={1}
              fov={45}
              pointerEvents="none"
            >
              <ShaderGradient
                control="props"
                type={palette.type}
                shader="defaults"
                animate={animate ? "on" : "off"}
                uSpeed={0.28}
                uStrength={3.1}
                uDensity={1.25}
                uFrequency={4.5}
                uAmplitude={1.1}
                color1={palette.color1}
                color2={palette.color2}
                color3={palette.color3}
                lightType="3d"
                brightness={palette.brightness}
                grain="off"
                cAzimuthAngle={180}
                cPolarAngle={95}
                cDistance={3.6}
                cameraZoom={1}
                positionX={-1.1}
                positionY={0}
                positionZ={0}
                rotationX={0}
                rotationY={12}
                rotationZ={45}
                reflection={0.14}
                enableCameraUpdate={false}
                toggleAxis={false}
                wireframe={false}
              />
            </ShaderGradientCanvas>
          </Suspense>
        </WebGLErrorBoundary>
      ) : engine === "neat" ? (
        <NeatMeshBanner variant="hero" speed={2.6} opacity={0.95} />
      ) : (
        fallbackLayer
      )}
    </div>
  );
}
