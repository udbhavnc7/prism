import { useCallback, useEffect, useLayoutEffect, useState } from "react";
import { motion, useReducedMotion } from "framer-motion";

import { api, ApiError } from "./api";
import AnalystWorkspace from "./components/AnalystWorkspace";
import CommandPalette from "./components/CommandPalette";
import CsvUploadDialog, { useDatasetUpload } from "./components/CsvUploadDialog";
import ThemePicker from "./components/ThemePicker";
import Dashboards from "./components/Dashboards";
import DataExplorer from "./components/DataExplorer";
import DatasetPanel from "./components/DatasetPanel";
import ExpertMode from "./components/ExpertMode";
import Explore from "./components/Explore";
import Forecast from "./components/Forecast";
import GovernanceOps from "./components/GovernanceOps";
import Insights from "./components/Insights";
import MetricLibrary from "./components/MetricLibrary";
import SourceRefresh from "./components/SourceRefresh";
import MLStudio from "./components/MLStudio";
import ReplayWorkspace from "./components/ReplayWorkspace";
import Registry from "./components/Registry";
import { ToastStack, useToast } from "./components/Toast";
import { PatternCraftSurface } from "./components/ui-kit/PatternCraftSurface";
import { triggerThemeViewTransition } from "./components/ui-kit/SkiperUI";
import WorkflowCoach, { type AppMode, type WorkflowProgress } from "./components/WorkflowCoach";
import Workspace from "./components/Workspace";
import { applyTheme, loadSavedTheme, type ThemeId } from "./theme";
import type { DatasetSummary, DatasetVersion, DemoDataset } from "./types";

interface NavGroup {
  section: string;
  items: { id: AppMode; label: string; badge?: string }[];
}

const NAV_GROUPS: NavGroup[] = [
  {
    section: "Workspace",
    items: [
      { id: "workspace", label: "Overview" },
      { id: "data", label: "Data Studio" },
      { id: "refresh", label: "Source refreshes" },
    ],
  },
  {
    section: "Analytics & BI",
    items: [
      { id: "analyst", label: "AI Analyst" },
      { id: "dashboards", label: "Dashboards" },
      { id: "metrics", label: "Shared metrics" },
      { id: "replay", label: "Replay & compare" },
    ],
  },
  {
    section: "Predictive AI",
    items: [
      { id: "ml", label: "ML Studio" },
      { id: "registry", label: "Model Registry" },
    ],
  },
  {
    section: "Statistical Labs",
    items: [
      { id: "insights", label: "Insights" },
      { id: "forecast", label: "Forecast" },
      { id: "explore", label: "Simulation Lab" },
    ],
  },
  {
    section: "Governance",
    items: [
      { id: "expert", label: "Expert Plan" },
      { id: "governance", label: "Privacy & Ops" },
    ],
  },
];

const MODE_TITLES: Record<AppMode, string> = {
  workspace: "Overview",
  data: "Data Studio · Schema, Distributions & PII",
  analyst: "AI Analyst · Verified SQL & Charts",
  dashboards: "Dashboards",
  metrics: "Shared metrics",
  replay: "Replay & compare",
  refresh: "Source refreshes",
  ml: "ML Studio · Leakage-Aware AutoML",
  registry: "Model Registry & Live Scorer",
  insights: "Autonomous Insight Discovery",
  forecast: "Time-Series Forecast & Backtests",
  explore: "Simulation Lab · Anomalies, Clusters, What-If & Joins",
  expert: "Expert Typed Plan (JSON)",
  governance: "Privacy, PII Audit & Operational Ops",
};

function NavIcon({ id }: { id: AppMode }) {
  const common = {
    width: 15,
    height: 15,
    viewBox: "0 0 24 24",
    fill: "none",
    stroke: "currentColor",
    strokeWidth: 1.9,
    strokeLinecap: "round" as const,
    strokeLinejoin: "round" as const,
  };
  switch (id) {
    case "workspace":
      return (
        <svg {...common}>
          <rect x="3" y="3" width="7" height="7" rx="1.5" />
          <rect x="14" y="3" width="7" height="7" rx="1.5" />
          <rect x="3" y="14" width="7" height="7" rx="1.5" />
          <rect x="14" y="14" width="7" height="7" rx="1.5" />
        </svg>
      );
    case "data":
      return (
        <svg {...common}>
          <ellipse cx="12" cy="5" rx="9" ry="3" />
          <path d="M3 5v14c0 1.66 4 3 9 3s9-1.34 9-3V5" />
          <path d="M3 12c0 1.66 4 3 9 3s9-1.34 9-3" />
        </svg>
      );
    case "analyst":
      return (
        <svg {...common}>
          <path d="M21 15a2 2 0 0 1-2 2H7l-4 4V5a2 2 0 0 1 2-2h14a2 2 0 0 1 2 2z" />
        </svg>
      );
    case "metrics":
      return <svg {...common}><path d="M18 4H6l7 8-7 8h12" /></svg>;
    case "refresh":
    case "replay":
      return <svg {...common}><path d="M3 7h14l-3-3m7 13H7l3 3M3 7v5m18 5v-5" /></svg>;
    case "dashboards":
      return (
        <svg {...common}>
          <path d="M3 3v18h18" />
          <path d="M18 17V9" />
          <path d="M13 17V5" />
          <path d="M8 17v-3" />
        </svg>
      );
    case "ml":
      return (
        <svg {...common}>
          <circle cx="12" cy="12" r="3" />
          <path d="M12 2v4m0 12v4M4.93 4.93l2.83 2.83m8.48 8.48 2.83 2.83M2 12h4m12 0h4M4.93 19.07l2.83-2.83m8.48-8.48 2.83-2.83" />
        </svg>
      );
    case "registry":
      return (
        <svg {...common}>
          <path d="M21 16V8a2 2 0 0 0-1-1.73l-7-4a2 2 0 0 0-2 0l-7 4A2 2 0 0 0 3 8v8a2 2 0 0 0 1 1.73l7 4a2 2 0 0 0 2 0l7-4A2 2 0 0 0 21 16z" />
          <polyline points="3.27 6.96 12 12.01 20.73 6.96" />
          <line x1="12" y1="22.08" x2="12" y2="12" />
        </svg>
      );
    case "insights":
      return (
        <svg {...common}>
          <circle cx="11" cy="11" r="8" />
          <line x1="21" y1="21" x2="16.65" y2="16.65" />
        </svg>
      );
    case "forecast":
      return (
        <svg {...common}>
          <polyline points="22 7 13.5 15.5 8.5 10.5 2 17" />
          <polyline points="16 7 22 7 22 13" />
        </svg>
      );
    case "explore":
      return (
        <svg {...common}>
          <polygon points="12 2 2 7 12 12 22 7 12 2" />
          <polyline points="2 17 12 22 22 17" />
          <polyline points="2 12 12 17 22 12" />
        </svg>
      );
    case "expert":
      return (
        <svg {...common}>
          <polyline points="16 18 22 12 16 6" />
          <polyline points="8 6 2 12 8 18" />
        </svg>
      );
    case "governance":
      return (
        <svg {...common}>
          <path d="M12 22s8-4 8-10V5l-8-3-8 3v7c0 6 8 10 8 10z" />
        </svg>
      );
  }
}

function messageOf(error: unknown): string {
  if (error instanceof ApiError || error instanceof Error) return error.message;
  return String(error);
}

export default function App() {
  const [mode, setMode] = useState<AppMode>("workspace");
  const [replaySource, setReplaySource] = useState<string | null>(null);
  const [theme, setTheme] = useState<ThemeId>(() => loadSavedTheme());
  const [paletteOpen, setPaletteOpen] = useState(false);
  const [mobileNavOpen, setMobileNavOpen] = useState(false);

  const [datasets, setDatasets] = useState<DatasetSummary[]>([]);
  const [demos, setDemos] = useState<DemoDataset[]>([]);
  const [version, setVersion] = useState<DatasetVersion | null>(null);
  const [starterQuestion, setStarterQuestion] = useState<string | null>(null);
  const [suggestedTarget, setSuggestedTarget] = useState<string | null>(null);
  const [uploading, setUploading] = useState(false);
  const { uploadDataset, pendingFilename, finish } = useDatasetUpload();
  const [error, setError] = useState<string | null>(null);
  const { toasts, push: pushToast, dismiss: dismissToast } = useToast();
  const reducedMotion = useReducedMotion();

  const [progress, setProgress] = useState<WorkflowProgress>({
    inspectedData: false,
    ranAnalysis: false,
    ranTraining: false,
    pinnedDashboard: false,
    scoredModel: false,
  });

  useLayoutEffect(() => {
    applyTheme(theme);
  }, [theme]);

  useEffect(() => {
    const onKeyDown = (e: KeyboardEvent) => {
      if ((e.ctrlKey || e.metaKey) && e.key.toLowerCase() === "k") {
        e.preventDefault();
        setPaletteOpen((open) => !open);
      }
    };
    window.addEventListener("keydown", onKeyDown);
    return () => window.removeEventListener("keydown", onKeyDown);
  }, []);

  const refresh = useCallback(async () => {
    try {
      const [dsRes, demoRes] = await Promise.all([api.listDatasets(), api.demoDatasets()]);
      setDatasets(dsRes.datasets);
      setDemos(demoRes.demos);
    } catch {
      // Backend status surfaces when an action runs.
    }
  }, []);

  useEffect(() => {
    void refresh();
  }, [refresh]);

  function openReplay(id: string) {
    setReplaySource(id);
    navigate("replay");
  }

  function navigate(next: AppMode) {
    setMode(next);
    setMobileNavOpen(false);
    if (next === "data" && version) {
      setProgress((prev) => ({ ...prev, inspectedData: true }));
    }
  }

  async function handleUpload(file: File) {
    setError(null);
    setUploading(true);
    try {
      const uploaded = await uploadDataset(file);
      if (!uploaded) return;
      setVersion(uploaded);
      setStarterQuestion(null);
      setSuggestedTarget(null);
      setProgress({
        inspectedData: false,
        ranAnalysis: false,
        ranTraining: false,
        pinnedDashboard: false,
        scoredModel: false,
      });
      pushToast(`Uploaded ${file.name} (${uploaded.rows.toLocaleString()} rows, v1)`, "ok");
      await refresh();
    } catch (caught) {
      setError(messageOf(caught));
    } finally {
      setUploading(false);
    }
  }

  async function handleSelect(datasetId: string, versionId?: string) {
    setError(null);
    try {
      const { versions } = await api.versions(datasetId);
      if (versions.length) {
        const picked =
          (versionId && versions.find((v) => v.id === versionId)) ||
          versions[versions.length - 1];
        setVersion(picked);
        setStarterQuestion(null);
        setSuggestedTarget(null);
      }
    } catch (caught) {
      setError(messageOf(caught));
    }
  }

  function handleDemoOrVersionLoaded(
    v: DatasetVersion,
    question?: string,
    target?: string,
    nextMode?: AppMode,
  ) {
    setVersion(v);
    setStarterQuestion(question ?? null);
    setSuggestedTarget(target ?? null);
    setProgress({
      inspectedData: nextMode === "data",
      ranAnalysis: false,
      ranTraining: false,
      pinnedDashboard: false,
      scoredModel: false,
    });
    if (nextMode) {
      setMode(nextMode);
    }
    pushToast(`Loaded ${v.rows.toLocaleString()} rows (v${v.version})`, "ok");
    void refresh();
  }

  async function handleQuickLoadDemoFromPalette(demo: DemoDataset) {
    setError(null);
    try {
      const loaded = await api.loadDemo(demo.slug);
      const isML =
        demo.workflow === "ml" || demo.slug === "churn" || demo.slug === "housing";
      handleDemoOrVersionLoaded(
        loaded,
        demo.starter_question,
        demo.suggested_target,
        isML ? "ml" : "analyst",
      );
    } catch (caught) {
      setError(messageOf(caught));
    }
  }

  const activeDsName =
    (version && datasets.find((d) => d.dataset_id === version.dataset_id)?.name) ||
    version?.dataset_id ||
    null;

  return (
    <div className="studio-shell">
      {mobileNavOpen && <button className="rail-scrim" aria-label="Close menu" onClick={() => setMobileNavOpen(false)} />}
      <aside id="studio-navigation" className={`app-rail ${mobileNavOpen ? "is-open" : ""}`} aria-label="Workspace navigation">
        <div className="rail-head">
          <button
            type="button"
            className="brand brand--btn"
            onClick={() => navigate("workspace")}
          >
            <span className="brand__prism" aria-hidden="true" />
            <span className="brand__mark">PRISM</span>
          </button>
        </div>

        <nav className="rail-nav">
          {NAV_GROUPS.map((group) => (
            <div key={group.section} className="rail-group">
              <div className="rail-group__title">{group.section}</div>
              {group.items.map((item) => {
                const isActive = mode === item.id;
                return (
                  <button
                    key={item.id}
                    type="button"
                    aria-current={isActive ? "page" : undefined}
                    className={`rail-link relative ${isActive ? "is-active" : ""}`}
                    onClick={() => navigate(item.id)}
                  >
                    {isActive && (
                      <motion.span
                        layoutId="prism-rail-pill"
                        aria-hidden="true"
                        transition={
                          reducedMotion
                            ? { duration: 0 }
                            : { type: "spring", stiffness: 420, damping: 34 }
                        }
                        className="pointer-events-none absolute inset-0 -z-10 rounded-[inherit] border border-[color-mix(in_srgb,var(--accent)_42%,var(--line))] bg-[var(--accent-soft)]"
                      />
                    )}
                    <NavIcon id={item.id} />
                    <span>{item.label}</span>
                  </button>
                );
              })}
            </div>
          ))}
        </nav>

        <div className="rail-datasets">
          <DatasetPanel
            datasets={datasets}
            version={version}
            uploading={uploading}
            onUpload={handleUpload}
            onSelect={handleSelect}
            onOpenExplorer={() => navigate("data")}
          />
        </div>
      </aside>

      <div className="studio-stage relative">
        <PatternCraftSurface variant="dashed-top-fade" opacity={0.85} />
        <header className="studio-bar">
          <div className="studio-bar__left">
            <button
              type="button"
              className="btn btn--ghost btn--small mobile-nav-toggle"
              onClick={() => setMobileNavOpen((v) => !v)}
              aria-label="Toggle menu"
              aria-expanded={mobileNavOpen}
              aria-controls="studio-navigation"
            >
              ☰ Menu
            </button>
            <div className="studio-bar__crumb">
              <span className="crumb-parent">Studio <span aria-hidden="true">/</span></span>
              <span className="studio-bar__title">{MODE_TITLES[mode]}</span>
              {version ? (
                <span className="chip chip--accent chip--compact">
                  {activeDsName} · v{version.version} ({version.rows.toLocaleString()} rows)
                </span>
              ) : (
                <span className="chip chip--compact">No dataset loaded</span>
              )}
            </div>
          </div>

          <div className="studio-bar__right">
            <button
              type="button"
              className="cmd-trigger"
              onClick={() => setPaletteOpen(true)}
              title="Open Command Palette (Ctrl+K)"
            >
              <span>Search studio</span>
              <kbd className="kbd">Ctrl+K</kbd>
            </button>

            <ThemePicker theme={theme} onChange={setTheme} />
          </div>
        </header>

        <main key={mode} className="studio-canvas" data-mode={mode}>
          {error && (
            <section className="panel error">
              <strong>Error:</strong> {error}
            </section>
          )}

          {mode !== "refresh" && mode !== "replay" && mode !== "metrics" && <WorkflowCoach
            mode={mode}
            version={version}
            datasets={datasets}
            suggestedTarget={suggestedTarget}
            uploading={uploading}
            progress={progress}
            onNavigate={navigate}
            onUpload={handleUpload}
            onDemoLoaded={handleDemoOrVersionLoaded}
          />}

          {mode === "workspace" ? (
            <Workspace
              datasets={datasets}
              version={version}
              uploading={uploading}
              onUpload={handleUpload}
              onVersionLoaded={handleDemoOrVersionLoaded}
              onNavigate={navigate}
            />
          ) : mode === "analyst" ? (
            <AnalystWorkspace
              onReplay={openReplay}
              version={version}
              initialQuestion={starterQuestion}
              onOpenMetrics={() => navigate("metrics")}
              onOpenExpert={() => navigate("expert")}
              onCompleted={() => setProgress((p) => ({ ...p, ranAnalysis: true }))}
              onPinned={() => setProgress((p) => ({ ...p, pinnedDashboard: true }))}
              onToast={pushToast}
            />
          ) : mode === "data" ? (
            <DataExplorer
              version={version}
              onVersionPatched={(v) => {
                setVersion(v);
                setProgress((p) => ({ ...p, inspectedData: true }));
                void refresh();
              }}
              onToast={pushToast}
            />
          ) : mode === "ml" ? (
            <MLStudio
              version={version}
              suggestedTarget={suggestedTarget}
              onOpenRegistry={() => navigate("registry")}
              onTrained={() => {
                setProgress((p) => ({ ...p, ranTraining: true }));
                pushToast("Model trained, evaluated on holdout & registered!", "ok");
              }}
            />
          ) : mode === "insights" ? (
            <Insights version={version} />
          ) : mode === "forecast" ? (
            <Forecast version={version} />
          ) : mode === "dashboards" ? (
            <Dashboards onReplay={openReplay} version={version} />
          ) : mode === "metrics" ? (
            <MetricLibrary key={version?.id} version={version} onAsk={name => {
              setStarterQuestion(name); navigate("analyst");
            }} />
          ) : mode === "refresh" ? (
            <SourceRefresh datasets={datasets} initial={version?.dataset_id} onChanged={refresh} />
          ) : mode === "replay" ? (
            <ReplayWorkspace initialId={replaySource} onVersionAdded={refresh} uploadDataset={uploadDataset} />
          ) : mode === "expert" ? (
            <ExpertMode version={version} onReplay={openReplay} />
          ) : mode === "explore" ? (
            <Explore version={version} datasets={datasets} />
          ) : mode === "governance" ? (
            <GovernanceOps
              datasets={datasets}
              version={version}
              onDatasetDeleted={(deletedId) => {
                if (version?.dataset_id === deletedId) setVersion(null);
                void refresh();
              }}
              onToast={pushToast}
            />
          ) : (
            <Registry
              onPredicted={() => {
                setProgress((p) => ({ ...p, scoredModel: true }));
              }}
            />
          )}
        </main>
      </div>

      <CommandPalette
        open={paletteOpen}
        onClose={() => setPaletteOpen(false)}
        datasets={datasets}
        demos={demos}
        onNavigate={navigate}
        onThemeChange={(nextTheme) => {
          triggerThemeViewTransition(() => setTheme(nextTheme));
          pushToast(`Theme switched`, "info");
        }}
        onSelectDataset={(dsId) => void handleSelect(dsId)}
        onLoadDemo={(demo) => void handleQuickLoadDemoFromPalette(demo)}
      />

      <ToastStack toasts={toasts} onDismiss={dismissToast} />
      {pendingFilename !== null && <CsvUploadDialog filename={pendingFilename} onFinish={finish} />}
    </div>
  );
}
