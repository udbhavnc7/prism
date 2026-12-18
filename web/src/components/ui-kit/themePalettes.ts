import type { NeatConfig } from "@firecms/neat";
import type { ThemeId } from "../../theme";

export type BackdropEngine = "shadergradient" | "neat" | "threeui";

const ENGINE_STORAGE_KEY = "prism.backdrop_engine";

export function loadSavedBackdropEngine(): BackdropEngine {
  try {
    const raw = window.localStorage.getItem(ENGINE_STORAGE_KEY) as BackdropEngine | null;
    if (raw === "shadergradient" || raw === "neat" || raw === "threeui") return raw;
  } catch {
    // ignore storage failures
  }
  return "shadergradient";
}

export function saveBackdropEngine(engine: BackdropEngine): void {
  try {
    window.localStorage.setItem(ENGINE_STORAGE_KEY, engine);
  } catch {
    // ignore
  }
  window.dispatchEvent(new CustomEvent("prism-backdrop-change", { detail: engine }));
}

export interface ThemePaletteSpec {
  shader: {
    color1: string;
    color2: string;
    color3: string;
    type: "plane" | "waterPlane" | "sphere";
    brightness: number;
  };
  neat: Pick<NeatConfig, "colors" | "backgroundColor" | "shadows" | "highlights">;
  beam: [string, string];
}

export const THEME_PALETTES: Record<ThemeId, ThemePaletteSpec> = {
  spectrum: {
    shader: { color1: "#5b46bd", color2: "#50d8dd", color3: "#2f2862", type: "waterPlane", brightness: 1.15 },
    neat: {
      colors: [
        { color: "#5b46bd", enabled: true },
        { color: "#50d8dd", enabled: true },
        { color: "#8c7bff", enabled: true },
        { color: "#2f2862", enabled: true },
      ],
      backgroundColor: "#241e52",
      shadows: 2,
      highlights: 6,
    },
    beam: ["#8c7bff", "#50d8dd"],
  },
  blueprint: {
    shader: { color1: "#0c2d6b", color2: "#62affb", color3: "#a1f2ff", type: "plane", brightness: 1.1 },
    neat: {
      colors: [
        { color: "#102e64", enabled: true },
        { color: "#62affb", enabled: true },
        { color: "#a1f2ff", enabled: true },
        { color: "#091e44", enabled: true },
      ],
      backgroundColor: "#091e44",
      shadows: 3,
      highlights: 5,
    },
    beam: ["#7cc6ff", "#a1f2ff"],
  },
  quartz: {
    shader: { color1: "#974566", color2: "#ea91ac", color3: "#ffe2b1", type: "waterPlane", brightness: 1.2 },
    neat: {
      colors: [
        { color: "#974566", enabled: true },
        { color: "#ea91ac", enabled: true },
        { color: "#ffe2b1", enabled: true },
        { color: "#492334", enabled: true },
      ],
      backgroundColor: "#492334",
      shadows: 2,
      highlights: 6,
    },
    beam: ["#ea91ac", "#ffe2b1"],
  },
  tidal: {
    shader: { color1: "#073b42", color2: "#45dcc8", color3: "#75bdff", type: "waterPlane", brightness: 1.15 },
    neat: {
      colors: [
        { color: "#073b42", enabled: true },
        { color: "#45dcc8", enabled: true },
        { color: "#75bdff", enabled: true },
        { color: "#072426", enabled: true },
      ],
      backgroundColor: "#072426",
      shadows: 2,
      highlights: 5,
    },
    beam: ["#65e3d0", "#75bdff"],
  },
  solar: {
    shader: { color1: "#522315", color2: "#ff7c40", color3: "#fbd27a", type: "plane", brightness: 1.15 },
    neat: {
      colors: [
        { color: "#522315", enabled: true },
        { color: "#ff7c40", enabled: true },
        { color: "#fbd27a", enabled: true },
        { color: "#201918", enabled: true },
      ],
      backgroundColor: "#201918",
      shadows: 3,
      highlights: 6,
    },
    beam: ["#ff9b59", "#fbd27a"],
  },
  atlas: {
    shader: { color1: "#292f46", color2: "#c3b68b", color3: "#b2ccef", type: "plane", brightness: 1.1 },
    neat: {
      colors: [
        { color: "#292f46", enabled: true },
        { color: "#596793", enabled: true },
        { color: "#c3b68b", enabled: true },
        { color: "#b2ccef", enabled: true },
      ],
      backgroundColor: "#292f46",
      shadows: 2,
      highlights: 5,
    },
    beam: ["#596793", "#c3b68b"],
  },
  ultraviolet: {
    shader: { color1: "#3d1957", color2: "#d68eff", color3: "#ff8dc5", type: "waterPlane", brightness: 1.2 },
    neat: {
      colors: [
        { color: "#3d1957", enabled: true },
        { color: "#d68eff", enabled: true },
        { color: "#ff8dc5", enabled: true },
        { color: "#1d102d", enabled: true },
      ],
      backgroundColor: "#1d102d",
      shadows: 2,
      highlights: 6,
    },
    beam: ["#d68eff", "#ff8dc5"],
  },
  moss: {
    shader: { color1: "#243c2c", color2: "#a9d383", color3: "#e6ce90", type: "waterPlane", brightness: 1.1 },
    neat: {
      colors: [
        { color: "#243c2c", enabled: true },
        { color: "#577b4a", enabled: true },
        { color: "#a9d383", enabled: true },
        { color: "#e6ce90", enabled: true },
      ],
      backgroundColor: "#243c2c",
      shadows: 2,
      highlights: 5,
    },
    beam: ["#a9d383", "#e6ce90"],
  },
  graphite: {
    shader: { color1: "#202321", color2: "#bcf473", color3: "#c1d6ca", type: "plane", brightness: 1.05 },
    neat: {
      colors: [
        { color: "#161817", enabled: true },
        { color: "#2a3527", enabled: true },
        { color: "#c4ef75", enabled: true },
        { color: "#c1d6ca", enabled: true },
      ],
      backgroundColor: "#161817",
      shadows: 3,
      highlights: 5,
    },
    beam: ["#c4ef75", "#c1d6ca"],
  },
  ivory: {
    shader: { color1: "#4a3319", color2: "#c49a52", color3: "#efe2ca", type: "waterPlane", brightness: 1.1 },
    neat: {
      colors: [
        { color: "#4a3319", enabled: true },
        { color: "#8f6226", enabled: true },
        { color: "#c49a52", enabled: true },
        { color: "#3f6b62", enabled: true },
      ],
      backgroundColor: "#332312",
      shadows: 2,
      highlights: 6,
    },
    beam: ["#b47d34", "#c49a52"],
  },
  obsidian: {
    shader: { color1: "#131823", color2: "#e5ab4b", color3: "#60a5fa", type: "waterPlane", brightness: 1.15 },
    neat: {
      colors: [
        { color: "#0c0f16", enabled: true },
        { color: "#1a2131", enabled: true },
        { color: "#e5ab4b", enabled: true },
        { color: "#60a5fa", enabled: true },
      ],
      backgroundColor: "#0c0f16",
      shadows: 3,
      highlights: 6,
    },
    beam: ["#e5ab4b", "#60a5fa"],
  },
  emerald: {
    shader: { color1: "#071511", color2: "#34d399", color3: "#d9b970", type: "waterPlane", brightness: 1.15 },
    neat: {
      colors: [
        { color: "#071511", enabled: true },
        { color: "#109e6c", enabled: true },
        { color: "#34d399", enabled: true },
        { color: "#d9b970", enabled: true },
      ],
      backgroundColor: "#071511",
      shadows: 3,
      highlights: 6,
    },
    beam: ["#34d399", "#d9b970"],
  },
  sapphire: {
    shader: { color1: "#070d1b", color2: "#38bdf8", color3: "#a78bfa", type: "waterPlane", brightness: 1.2 },
    neat: {
      colors: [
        { color: "#070d1b", enabled: true },
        { color: "#0284c7", enabled: true },
        { color: "#38bdf8", enabled: true },
        { color: "#a78bfa", enabled: true },
      ],
      backgroundColor: "#070d1b",
      shadows: 2,
      highlights: 6,
    },
    beam: ["#38bdf8", "#a78bfa"],
  },
  alabaster: {
    shader: { color1: "#1e293b", color2: "#4f46e5", color3: "#0ea5e9", type: "waterPlane", brightness: 1.15 },
    neat: {
      colors: [
        { color: "#1e293b", enabled: true },
        { color: "#4f46e5", enabled: true },
        { color: "#0ea5e9", enabled: true },
        { color: "#8b5cf6", enabled: true },
      ],
      backgroundColor: "#1e293b",
      shadows: 2,
      highlights: 6,
    },
    beam: ["#4f46e5", "#0ea5e9"],
  },
};

export function readCurrentThemeId(): ThemeId {
  const attr = document.documentElement.getAttribute("data-theme") as ThemeId | null;
  return attr && attr in THEME_PALETTES ? attr : "spectrum";
}
