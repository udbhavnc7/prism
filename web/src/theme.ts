export type ThemeId = "ivory" | "obsidian" | "emerald" | "sapphire" | "alabaster"
  | "spectrum" | "blueprint" | "quartz" | "tidal" | "solar" | "atlas" | "ultraviolet" | "moss" | "graphite";

export interface ThemeMeta {
  id: ThemeId;
  name: string;
  subtitle: string;
  isDark: boolean;
}

export const THEMES: ThemeMeta[] = [
  { id: "spectrum", name: "Spectrum Studio", subtitle: "Violet glass · soft daylight", isDark: false },
  { id: "blueprint", name: "Blueprint Lab", subtitle: "Cobalt drafting grid · precision", isDark: true },
  { id: "quartz", name: "Rose Quartz", subtitle: "Blush paper · rose glass", isDark: false },
  { id: "tidal", name: "Tidal Glass", subtitle: "Deep teal · waterlight", isDark: true },
  { id: "solar", name: "Solar Flare", subtitle: "Burnt orange · industrial ink", isDark: true },
  { id: "atlas", name: "Paper Atlas", subtitle: "Indigo ink · ruled linen", isDark: false },
  { id: "ultraviolet", name: "Ultraviolet", subtitle: "Orchid light · midnight plum", isDark: true },
  { id: "moss", name: "Moss Garden", subtitle: "Fern ink · sage stone", isDark: false },
  { id: "graphite", name: "Graphite Terminal", subtitle: "Compact graphite · signal lime", isDark: true },
  {
    id: "ivory",
    name: "Hermès Ivory",
    subtitle: "Warm parchment & bronze",
    isDark: false,
  },
  {
    id: "obsidian",
    name: "Obsidian Prism",
    subtitle: "Carbon slate & molten gold",
    isDark: true,
  },
  {
    id: "emerald",
    name: "Emerald Atelier",
    subtitle: "Botanical jade & champagne",
    isDark: true,
  },
  {
    id: "sapphire",
    name: "Sapphire Lab",
    subtitle: "Midnight cobalt & cyan",
    isDark: true,
  },
  {
    id: "alabaster",
    name: "Alabaster Studio",
    subtitle: "Crisp porcelain & indigo",
    isDark: false,
  },
];

const STORAGE_KEY = "prism.theme";

export function loadSavedTheme(): ThemeId {
  try {
    const raw = window.localStorage.getItem(STORAGE_KEY) as ThemeId | null;
    if (raw && THEMES.some((t) => t.id === raw)) return raw;
  } catch {
    // ignore storage failures
  }
  return "spectrum";
}

export function applyTheme(id: ThemeId): void {
  document.documentElement.setAttribute("data-theme", id);
  try {
    window.localStorage.setItem(STORAGE_KEY, id);
  } catch {
    // ignore
  }
  window.dispatchEvent(new CustomEvent("prism-theme-change", { detail: id }));
}

export function themeMeta(id: ThemeId): ThemeMeta {
  return THEMES.find((t) => t.id === id) ?? THEMES[0];
}

export interface ChartThemeColors {
  ink: string;
  muted: string;
  line: string;
  panelRaised: string;
  accent: string;
  accentSoft: string;
  ok: string;
  warn: string;
  err: string;
  palette: string[];
  isDark: boolean;
}

export function readChartTheme(): ChartThemeColors {
  const styles = getComputedStyle(document.documentElement);
  const val = (name: string, fallback: string) => styles.getPropertyValue(name).trim() || fallback;
  const themeId = (document.documentElement.getAttribute("data-theme") as ThemeId | null) ?? "spectrum";
  const meta = themeMeta(themeId);
  return {
    ink: val("--ink", "#1c1812"),
    muted: val("--muted", "#7f7566"),
    line: val("--line", "#ddd0b8"),
    panelRaised: val("--panel-raised", "#fffdf8"),
    accent: val("--accent", "#8f6226"),
    accentSoft: val("--accent-soft", "#efe2ca"),
    ok: val("--ok", "#2f7a43"),
    warn: val("--warn", "#a06a14"),
    err: val("--err", "#a63a2e"),
    palette: [
      val("--chart-1", "#9a6b30"),
      val("--chart-2", "#c49a52"),
      val("--chart-3", "#5e7a4a"),
      val("--chart-4", "#b07d62"),
      val("--chart-5", "#3f6b62"),
      val("--chart-6", "#7a6a52"),
    ],
    isDark: meta.isDark,
  };
}
