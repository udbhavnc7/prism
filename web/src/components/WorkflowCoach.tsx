import { useEffect, useRef, useState } from "react";

import { api, ApiError } from "../api";
import type { DatasetSummary, DatasetVersion, DemoDataset } from "../types";

export type AppMode =
  | "workspace"
  | "analyst"
  | "data"
  | "refresh"
  | "ml"
  | "insights"
  | "forecast"
  | "metrics"
  | "replay"
  | "dashboards"
  | "expert"
  | "explore"
  | "registry"
  | "governance";

const DATA_MODES = new Set<AppMode>([
  "analyst",
  "data",
  "ml",
  "insights",
  "forecast",
  "explore",
  "expert",
]);

export interface WorkflowProgress {
  inspectedData: boolean;
  ranAnalysis: boolean;
  ranTraining: boolean;
  pinnedDashboard: boolean;
  scoredModel: boolean;
}

interface Props {
  mode: AppMode;
  version: DatasetVersion | null;
  datasets: DatasetSummary[];
  suggestedTarget: string | null;
  uploading: boolean;
  progress: WorkflowProgress;
  onNavigate: (mode: AppMode) => void;
  onUpload: (file: File) => void;
  onDemoLoaded: (
    v: DatasetVersion,
    starterQuestion?: string,
    suggestedTarget?: string,
    nextMode?: AppMode,
  ) => void;
}

function messageOf(error: unknown): string {
  if (error instanceof ApiError || error instanceof Error) return error.message;
  return String(error);
}

export default function WorkflowCoach({
  mode,
  version,
  datasets,
  suggestedTarget,
  uploading,
  progress,
  onNavigate,
  onUpload,
  onDemoLoaded,
}: Props) {
  const fileRef = useRef<HTMLInputElement | null>(null);
  const [demos, setDemos] = useState<DemoDataset[]>([]);
  const [loadingSlug, setLoadingSlug] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    if (version && mode !== "workspace") return;
    void api
      .demoDatasets()
      .then((res) => setDemos(res.demos))
      .catch(() => setDemos([]));
  }, [version, mode]);

  async function quickLoadDemo(demo: DemoDataset) {
    setError(null);
    setLoadingSlug(demo.slug);
    try {
      const loaded = await api.loadDemo(demo.slug);
      const isML =
        demo.workflow === "ml" ||
        demo.slug === "churn" ||
        demo.slug === "housing" ||
        demo.domain.toLowerCase().includes("ml") ||
        demo.domain.toLowerCase().includes("regression");
      const preferred: AppMode =
        mode === "workspace" ? (isML ? "ml" : "analyst") : mode;
      onDemoLoaded(loaded, demo.starter_question, demo.suggested_target, preferred);
    } catch (caught) {
      setError(messageOf(caught));
    } finally {
      setLoadingSlug(null);
    }
  }

  const datasetName =
    (version && datasets.find((d) => d.dataset_id === version.dataset_id)?.name) ||
    version?.dataset_id ||
    null;

  const isMLFlow =
    Boolean(suggestedTarget) ||
    mode === "ml" ||
    mode === "registry" ||
    (datasetName?.toLowerCase().includes("churn") ?? false) ||
    (datasetName?.toLowerCase().includes("housing") ?? false);

  const step1Done = Boolean(version);
  const step2Done = Boolean(version && (progress.inspectedData || version.version > 1));
  const step3Done = isMLFlow ? progress.ranTraining : progress.ranAnalysis;
  const step4Done = isMLFlow ? progress.scoredModel : progress.pinnedDashboard;

  let guideText = "";
  let ctaLabel = "";
  let ctaMode: AppMode | null = null;

  if (!version) {
    guideText = "Upload a file or choose a sample dataset to get started.";
    if (mode !== "workspace") {
      ctaLabel = "Workspace";
      ctaMode = "workspace";
    }
  } else if (mode === "workspace") {
    if (version.warnings.length > 0 && !step2Done) {
      guideText = `${version.warnings.length} quality notice${version.warnings.length === 1 ? "" : "s"} detected — review schema types or go straight to analysis.`;
      ctaLabel = "Check schema";
      ctaMode = "data";
    } else if (isMLFlow) {
      guideText = `Ready for leakage-aware AutoML targeting ${suggestedTarget ?? "your target column"}.`;
      ctaLabel = "Open ML Studio";
      ctaMode = "ml";
    } else {
      guideText = "Dataset profiled and immutable. Ask a business question in AI Analyst.";
      ctaLabel = "Ask AI Analyst";
      ctaMode = "analyst";
    }
  } else if (mode === "data") {
    guideText =
      "Adjust a column's role or dtype to mint a new immutable version (v+1), or move to analysis.";
    ctaLabel = isMLFlow ? "Continue to ML Studio" : "Continue to AI Analyst";
    ctaMode = isMLFlow ? "ml" : "analyst";
  } else if (mode === "analyst") {
    if (progress.ranAnalysis && !progress.pinnedDashboard) {
      guideText = "Result executed with SQL proof. Refine filters, export report, or pin it to a dashboard.";
      ctaLabel = "Open Dashboards";
      ctaMode = "dashboards";
    } else {
      guideText =
        "Pick a prompt chip or type your question. Use Preview plan first, or Run analysis directly.";
      ctaLabel = "Scan auto-insights";
      ctaMode = "insights";
    }
  } else if (mode === "ml") {
    if (progress.ranTraining) {
      guideText = "Model trained & registered with holdout diagnostics. Score live rows in Registry.";
      ctaLabel = "Score in Registry";
      ctaMode = "registry";
    } else {
      guideText =
        "1. Pick target & CV split -> 2. Inspect leakage gate & toggle features -> 3. Train Pipeline CV.";
      ctaLabel = "Inspect Data";
      ctaMode = "data";
    }
  } else if (mode === "insights") {
    guideText =
      "PRISM tests statistical shifts & correlations with multiple-testing correction before reporting.";
    ctaLabel = "Forecast next periods";
    ctaMode = "forecast";
  } else if (mode === "forecast") {
    guideText = "Walk-forward backtest picks the lowest-error baseline model with confidence intervals.";
    ctaLabel = "What-if & anomalies";
    ctaMode = "explore";
  } else if (mode === "explore") {
    guideText = "Switch sub-tabs above to scan robust IQR/MAD outliers, K-Means segments, what-if levers, or joins.";
    ctaLabel = "AI Analyst";
    ctaMode = "analyst";
  } else if (mode === "dashboards") {
    guideText = "Pinned charts stay locked to their executed SQL artifacts — edits only change visual layout.";
    ctaLabel = "New analysis";
    ctaMode = "analyst";
  } else if (mode === "registry") {
    guideText = "Pick any registered model on the left to inspect its model card and score new rows.";
    ctaLabel = "Train new model";
    ctaMode = "ml";
  } else if (mode === "expert") {
    guideText = "Author raw JSON analysis plans, run dry validation, and execute directly over DuckDB.";
    ctaLabel = "Back to AI Analyst";
    ctaMode = "analyst";
  } else if (mode === "governance") {
    guideText = "Inspect live p50/p95 query latency, zero-row schema context, and dataset retention purge.";
    ctaLabel = "Workspace";
    ctaMode = "workspace";
  }

  return (
    <div className="coach-wrap">
      <div className="workflow-coach" role="region" aria-label="Guided workflow">
        <div className="coach-steps">
          <button
            type="button"
            className={`coach-step ${step1Done ? "is-done" : ""} ${mode === "workspace" ? "is-current" : ""}`}
            onClick={() => onNavigate("workspace")}
          >
            <span className="coach-step__num">{step1Done ? "✓" : "1"}</span>
            <span>{datasetName ? `${datasetName} v${version?.version}` : "Load data"}</span>
          </button>
          <span className="coach-sep" aria-hidden="true">→</span>
          <button
            type="button"
            disabled={!version}
            className={`coach-step ${step2Done ? "is-done" : ""} ${mode === "data" ? "is-current" : ""}`}
            onClick={() => onNavigate("data")}
          >
            <span className="coach-step__num">{step2Done ? "✓" : "2"}</span>
            <span>Schema</span>
          </button>
          <span className="coach-sep" aria-hidden="true">→</span>
          <button
            type="button"
            disabled={!version}
            className={`coach-step ${step3Done ? "is-done" : ""} ${mode === "analyst" || mode === "ml" ? "is-current" : ""}`}
            onClick={() => onNavigate(isMLFlow ? "ml" : "analyst")}
          >
            <span className="coach-step__num">{step3Done ? "✓" : "3"}</span>
            <span>{isMLFlow ? "Train model" : "Analyze"}</span>
          </button>
          <span className="coach-sep" aria-hidden="true">→</span>
          <button
            type="button"
            className={`coach-step ${step4Done ? "is-done" : ""} ${mode === "dashboards" || mode === "registry" ? "is-current" : ""}`}
            onClick={() => onNavigate(isMLFlow ? "registry" : "dashboards")}
          >
            <span className="coach-step__num">{step4Done ? "✓" : "4"}</span>
            <span>{isMLFlow ? "Score" : "Dashboard"}</span>
          </button>
        </div>

        <div className="coach-hint">
          <span className="coach-hint__text">{guideText}</span>
          {ctaMode && (
            <button
              type="button"
              className="btn btn--soft btn--small"
              onClick={() => onNavigate(ctaMode!)}
            >
              {ctaLabel} →
            </button>
          )}
        </div>
      </div>

      {!version && DATA_MODES.has(mode) && (
        <section className="panel quickstart-strip">
          <div className="row-between">
            <div>
              <strong>No active dataset yet</strong>
              <p className="muted small" style={{ marginBottom: 0 }}>
                Load one of the built-in benchmarks or upload a CSV/XLSX/Parquet file to unlock this mode immediately.
              </p>
            </div>
            <div className="row-wrap">
              <input
                ref={fileRef}
                type="file"
                accept=".csv,.tsv,.txt,.xlsx,.xlsm,.parquet,.json"
                hidden
                onChange={(e) => {
                  const file = e.target.files?.[0];
                  if (file) onUpload(file);
                  e.target.value = "";
                }}
              />
              <button
                type="button"
                className="btn btn--primary btn--small"
                disabled={uploading || loadingSlug !== null}
                onClick={() => fileRef.current?.click()}
              >
                {uploading ? "Uploading…" : "+ Upload file"}
              </button>
              {demos.map((d) => (
                <button
                  key={d.slug}
                  type="button"
                  className="btn btn--soft btn--small"
                  disabled={uploading || loadingSlug !== null}
                  onClick={() => void quickLoadDemo(d)}
                >
                  {loadingSlug === d.slug ? "Loading…" : `Load ${d.title}`}
                </button>
              ))}
            </div>
          </div>
          {error && <p className="error-text">{error}</p>}
        </section>
      )}
    </div>
  );
}
