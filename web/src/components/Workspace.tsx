import { useEffect, useRef, useState } from "react";

import { api, ApiError } from "../api";
import HeroScene from "./HeroScene";
import { GlowHoverGrid, ShineBorder } from "./ui-kit/CraftworkMotion";
import { MotionRevealCard } from "./ui-kit/SkiperUI";
import { TailarkPathCard, TailarkStatsBento } from "./ui-kit/TailarkBento";
import { LumenCta } from "./ui-kit/ThreeUIControls";
import { formatBytes, shortHash } from "../format";
import type { DatasetSummary, DatasetVersion, DemoDataset, JobInfo } from "../types";
import type { AppMode } from "./WorkflowCoach";

function messageOf(error: unknown): string {
  if (error instanceof ApiError || error instanceof Error) return error.message;
  return String(error);
}

interface Props {
  datasets: DatasetSummary[];
  version: DatasetVersion | null;
  uploading: boolean;
  onUpload: (file: File) => void;
  onVersionLoaded: (
    v: DatasetVersion,
    starterQuestion?: string,
    suggestedTarget?: string,
    nextMode?: AppMode,
  ) => void;
  onNavigate: (mode: AppMode) => void;
}

export default function Workspace({
  datasets,
  version,
  uploading,
  onUpload,
  onVersionLoaded,
  onNavigate,
}: Props) {
  const inputRef = useRef<HTMLInputElement | null>(null);
  const [demos, setDemos] = useState<DemoDataset[]>([]);
  const [jobs, setJobs] = useState<JobInfo[]>([]);
  const [loadingSlug, setLoadingSlug] = useState<string | null>(null);
  const [dragging, setDragging] = useState(false);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    void api
      .demoDatasets()
      .then((res) => setDemos(res.demos))
      .catch(() => setDemos([]));
    void api
      .jobs(6)
      .then((res) => setJobs(res.jobs))
      .catch(() => setJobs([]));
  }, [datasets.length, version?.id]);

  async function handleLoadDemo(demo: DemoDataset, nextMode: AppMode) {
    setError(null);
    setLoadingSlug(demo.slug);
    try {
      const loaded = await api.loadDemo(demo.slug);
      onVersionLoaded(loaded, demo.starter_question, demo.suggested_target, nextMode);
    } catch (caught) {
      setError(messageOf(caught));
    } finally {
      setLoadingSlug(null);
    }
  }

  const measures = version?.columns.filter((c) => c.role === "measure") ?? [];
  const dimensions = version?.columns.filter((c) => c.role === "dimension") ?? [];
  const temporals = version?.columns.filter((c) => c.role === "temporal") ?? [];
  const totalNulls = version?.columns.reduce((acc, c) => acc + c.null_count, 0) ?? 0;

  return (
    <div className="workspace-stack">
      <div className="workspace-grid">
        <section
          className={`workspace-hero dropzone ${dragging ? "dropzone--active" : ""}`}
          onDragOver={(e) => {
            e.preventDefault();
            setDragging(true);
          }}
          onDragLeave={() => setDragging(false)}
          onDrop={(e) => {
            e.preventDefault();
            setDragging(false);
            const file = e.dataTransfer.files?.[0];
            if (file) onUpload(file);
          }}
        >
          <ShineBorder borderWidth={1.5} duration={14} />
          <HeroScene />
          <div className="hero-content">
            <h1>Dataset <em>workspace</em></h1>
            <p>Upload a file to explore its columns, ask a question, or train a model.</p>
            <input
              ref={inputRef}
              type="file"
              accept=".csv,.tsv,.txt,.xlsx,.xlsm,.parquet,.json"
              hidden
              onChange={(e) => {
                const file = e.target.files?.[0];
                if (file) onUpload(file);
                e.target.value = "";
              }}
            />
            <div className="ask__actions">
              <button
                className="btn meridian-key"
                onClick={() => inputRef.current?.click()}
                disabled={uploading}
              >
                <span>{uploading ? "Uploading…" : "↑  Upload dataset"}</span>
              </button>
              {version && (
                <LumenCta
                  variant="ghost"
                  label={`Inspect Schema (${version.columns.length} cols) →`}
                  onClick={() => onNavigate("data")}
                />
              )}
            </div>
            <small>Drag and drop · CSV, TSV, Excel, Parquet, JSON</small>
          </div>
        </section>

        <section className="starter-section">
          <div className="row-between">
            <div>
              <h2>Sample datasets</h2>
            </div>
            <span className="muted small">{demos.length} available</span>
          </div>
          {error && <p className="error-text">{error}</p>}
          {demos.length > 0 ? (
            <GlowHoverGrid
              className="demo-grid"
              items={demos.map((demo, idx) => {
                const isML =
                  demo.workflow === "ml" ||
                  demo.slug === "churn" ||
                  demo.slug === "housing" ||
                  demo.domain.toLowerCase().includes("ml") ||
                  demo.domain.toLowerCase().includes("regression");
                const primaryTarget: AppMode = isML ? "ml" : "analyst";
                const primaryLabel = isML ? "Train model →" : "Analyze →";
                return {
                  id: demo.slug,
                  element: (
                    <MotionRevealCard key={demo.slug} delay={idx * 0.04} className="demo-card">
                      <div className="demo-cover" data-domain={demo.slug} aria-hidden="true">
                        <i /><i /><i /><i /><i /><i /><i />
                      </div>
                      <div className="demo-card__head">
                        <strong>{demo.title}</strong>
                        <span className="chip chip--accent">{demo.domain}</span>
                      </div>
                      <p className="muted small">{demo.description}</p>
                      <div className="row-wrap">
                        <button
                          className="btn btn--small btn--primary"
                          disabled={loadingSlug !== null || uploading}
                          onClick={() => void handleLoadDemo(demo, primaryTarget)}
                        >
                          {loadingSlug === demo.slug ? "Loading…" : primaryLabel}
                        </button>
                        <button
                          className="btn btn--small btn--ghost"
                          disabled={loadingSlug !== null || uploading}
                          onClick={() => void handleLoadDemo(demo, "data")}
                        >
                          Inspect
                        </button>
                      </div>
                    </MotionRevealCard>
                  ),
                };
              })}
            />
          ) : (
            <p className="muted small">Upload your own dataset to begin.</p>
          )}
        </section>
      </div>

      {version && (
        <section className="panel">
          <div className="result__head">
            <div>
              <span className="eyebrow">Active Snapshot</span>
              <h2>Version v{version.version} ready</h2>
            </div>
            <div className="row-wrap">
              <span className="chip chip--ok mono">{version.id}</span>
              <span className="chip mono">sha {shortHash(version.content_hash)}</span>
            </div>
          </div>

          <TailarkStatsBento
            className="spacer-top-sm"
            items={[
              {
                id: "rows",
                label: "Rows",
                value: version.rows,
                sub: formatBytes(version.size_bytes),
                tone: "good",
              },
              {
                id: "schema",
                label: "Schema Columns",
                value: version.columns.length,
                suffix: " cols",
                sub: `${measures.length} num · ${dimensions.length} dim · ${temporals.length} time`,
              },
              {
                id: "quality",
                label: "Null Cells",
                value: totalNulls,
                sub: `${version.warnings.length} notice${version.warnings.length === 1 ? "" : "s"}`,
                tone: totalNulls > 0 ? "warn" : "good",
              },
            ]}
          />

          <div className="workflow-cards spacer-top-sm">
            <TailarkPathCard
              eyebrow="Sales & Analytics Path"
              title="Ask, Filter, Pin & Forecast."
              emphasis="Validated SQL proof on every chart."
              description="Compile plain-English questions into validated SQL plans, scan statistical insights, and pin charts to live dashboards."
              featured
              actions={
                <>
                  <button className="btn btn--primary btn--small" onClick={() => onNavigate("analyst")}>
                    AI Analyst →
                  </button>
                  <button className="btn btn--soft btn--small" onClick={() => onNavigate("insights")}>
                    Insights
                  </button>
                  <button className="btn btn--soft btn--small" onClick={() => onNavigate("forecast")}>
                    Forecast
                  </button>
                </>
              }
            />

            <TailarkPathCard
              eyebrow="AutoML & Diagnostics Path"
              title="Leakage Gate & Live Scoring."
              emphasis="Strict CV + holdout validation."
              description="Preview target & split safety, benchmark models vs dummy baseline, inspect ROC/residuals, and score rows in Registry."
              actions={
                <>
                  <button className="btn btn--primary btn--small" onClick={() => onNavigate("ml")}>
                    ML Studio →
                  </button>
                  <button className="btn btn--soft btn--small" onClick={() => onNavigate("explore")}>
                    Anomalies / What-If
                  </button>
                  <button className="btn btn--ghost btn--small" onClick={() => onNavigate("registry")}>
                    Registry
                  </button>
                </>
              }
            />
          </div>
        </section>
      )}

      {jobs.length > 0 && (
        <section className="panel">
          <div className="row-between">
            <h3>Recent execution ledger</h3>
            <span className="muted small">Latest {jobs.length} runs</span>
          </div>
          <div className="table-wrap">
            <table className="grid">
              <thead>
                <tr>
                  <th>Job</th>
                  <th>Kind</th>
                  <th>State</th>
                  <th>Stage</th>
                  <th>Created</th>
                </tr>
              </thead>
              <tbody>
                {jobs.map((job) => (
                  <tr key={job.id}>
                    <td className="mono small">{job.id}</td>
                    <td>
                      <span className="chip">{job.kind ?? "job"}</span>
                    </td>
                    <td>
                      <span
                        className={
                          job.state === "SUCCEEDED"
                            ? "chip chip--ok"
                            : job.state === "FAILED" || job.state === "CANCELLED"
                              ? "chip chip--err"
                              : "chip chip--accent"
                        }
                      >
                        {job.state}
                      </span>
                    </td>
                    <td className="muted small mono">{job.stage ?? "—"}</td>
                    <td className="muted small">
                      {job.created_at ? job.created_at.slice(0, 19).replace("T", " ") : "—"}
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        </section>
      )}
    </div>
  );
}
