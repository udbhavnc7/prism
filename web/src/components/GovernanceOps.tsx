import { useCallback, useEffect, useState } from "react";

import { api, ApiError } from "../api";
import { formatBytes } from "../format";
import type {
  DatasetSummary,
  DatasetVersion,
  PlanContextPreview,
  SystemStatus,
} from "../types";

interface Props {
  datasets: DatasetSummary[];
  version: DatasetVersion | null;
  onDatasetDeleted: (deletedId: string) => void;
  onToast: (message: string, tone?: "ok" | "warn" | "err" | "info") => void;
}

function messageOf(error: unknown): string {
  if (error instanceof ApiError || error instanceof Error) return error.message;
  return String(error);
}

export default function GovernanceOps({ datasets, version, onDatasetDeleted, onToast }: Props) {
  const [status, setStatus] = useState<SystemStatus | null>(null);
  const [contextPreview, setContextPreview] = useState<PlanContextPreview | null>(null);
  const [confirmDeleteId, setConfirmDeleteId] = useState<string | null>(null);
  const [busyId, setBusyId] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);

  const loadAll = useCallback(async () => {
    setError(null);
    try {
      const s = await api.systemStatus();
      setStatus(s);
    } catch (caught) {
      setError(messageOf(caught));
    }
    if (version) {
      try {
        setContextPreview(await api.planContext(version.id));
      } catch {
        setContextPreview(null);
      }
    } else {
      setContextPreview(null);
    }
  }, [version]);

  useEffect(() => {
    void loadAll();
  }, [loadAll]);

  async function handleDeleteDataset(datasetId: string) {
    setBusyId(datasetId);
    setError(null);
    try {
      const res = await api.deleteDataset(datasetId);
      setConfirmDeleteId(null);
      onToast(`Purged dataset (${res.versions_removed} version artifact(s) removed).`, "info");
      onDatasetDeleted(datasetId);
      await loadAll();
    } catch (caught) {
      setError(messageOf(caught));
    } finally {
      setBusyId(null);
    }
  }

  return (
    <div className="workspace-stack">
      <section className="panel">
        <div className="row-between">
          <div>
            <span className="eyebrow">Operations &amp; Safety Telemetry</span>
            <h2>System Health, Latency &amp; Execution Budgets</h2>
          </div>
          <button type="button" className="btn btn--soft btn--small" onClick={() => void loadAll()}>
            ↻ Refresh Telemetry
          </button>
        </div>
        {error && <p className="error-text">{error}</p>}

        {status && (
          <>
            <div className="metric-grid spacer-top-sm">
              <div className="metric metric--good">
                <span className="metric__label">Latency p50 / p95</span>
                <span className="metric__value">
                  {status.latency_ms.p50 !== null ? `${status.latency_ms.p50}ms` : "—"}
                  {" / "}
                  {status.latency_ms.p95 !== null ? `${status.latency_ms.p95}ms` : "—"}
                </span>
                <span className="metric__sub">{status.latency_ms.samples} completed jobs</span>
              </div>
              <div className="metric">
                <span className="metric__label">Job Outcomes</span>
                <span className="metric__value">
                  {status.jobs.succeeded} / {status.jobs.total}
                </span>
                <span className="metric__sub">
                  {status.jobs.failed} failed · {status.jobs.cancelled} cancelled
                </span>
              </div>
              <div className={`metric ${status.pii_redacted_columns > 0 ? "metric--warn" : "metric--good"}`}>
                <span className="metric__label">PII Columns Protected</span>
                <span className="metric__value">{status.pii_redacted_columns}</span>
                <span className="metric__sub">{status.privacy_mode.replace(/_/g, " ")}</span>
              </div>
              <div className="metric">
                <span className="metric__label">Artifact Store</span>
                <span className="metric__value">{formatBytes(status.storage_bytes)}</span>
                <span className="metric__sub">
                  {status.datasets} datasets · {status.models} models · {status.dashboards} boards
                </span>
              </div>
            </div>

            <div className="chips spacer-top-sm">
              {Object.entries(status.budgets).map(([k, v]) => (
                <span className="chip mono" key={k}>
                  {k}: {String(v)}
                </span>
              ))}
            </div>
          </>
        )}
      </section>

      <section className="panel">
        <div className="row-between">
          <div>
            <span className="eyebrow">Privacy Boundary</span>
            <h2>Zero-Row Redacted Planner Context</h2>
          </div>
          {contextPreview && (
            <span className="chip chip--ok">Raw rows shared: {contextPreview.raw_rows_shared}</span>
          )}
        </div>
        <p className="muted small">
          PRISM defaults to 100% local deterministic CPU planning. Even if an external LLM endpoint
          is enabled, only masked column metadata below leaves the host — raw rows, identifiers, and
          PII samples never leak.
        </p>

        {contextPreview ? (
          <pre className="sql">{JSON.stringify(contextPreview, null, 2)}</pre>
        ) : (
          <p className="muted small">Load a dataset to inspect its redacted planner context.</p>
        )}
      </section>

      <section className="panel">
        <div className="row-between">
          <div>
            <span className="eyebrow">Retention &amp; Data Hygiene</span>
            <h2>Stored Datasets &amp; Artifact Purge</h2>
          </div>
          <span className="chip">{datasets.length} datasets</span>
        </div>
        <div className="table-wrap">
          <table className="grid">
            <thead>
              <tr>
                <th>Dataset</th>
                <th className="num">Versions</th>
                <th>Created</th>
                <th className="num">Actions</th>
              </tr>
            </thead>
            <tbody>
              {datasets.map((ds) => (
                <tr key={ds.dataset_id}>
                  <td>
                    <strong>{ds.name}</strong>
                    <div className="muted mono small">{ds.dataset_id}</div>
                  </td>
                  <td className="num">
                    {ds.version_count} (latest v{ds.latest_version})
                  </td>
                  <td className="muted small">
                    {ds.created_at ? ds.created_at.slice(0, 19).replace("T", " ") : "—"}
                  </td>
                  <td className="num">
                    <div className="row-wrap" style={{ justifyContent: "flex-end" }}>
                      {confirmDeleteId === ds.dataset_id ? (
                        <>
                          <button
                            type="button"
                            className="btn btn--danger btn--small"
                            disabled={busyId === ds.dataset_id}
                            onClick={() => void handleDeleteDataset(ds.dataset_id)}
                          >
                            {busyId === ds.dataset_id ? "Purging…" : "Confirm purge"}
                          </button>
                          <button
                            type="button"
                            className="btn btn--ghost btn--small"
                            onClick={() => setConfirmDeleteId(null)}
                          >
                            Cancel
                          </button>
                        </>
                      ) : (
                        <button
                          type="button"
                          className="btn btn--danger btn--small"
                          onClick={() => setConfirmDeleteId(ds.dataset_id)}
                        >
                          Purge dataset
                        </button>
                      )}
                    </div>
                  </td>
                </tr>
              ))}
              {datasets.length === 0 && (
                <tr>
                  <td colSpan={4} className="muted small">
                    No stored datasets.
                  </td>
                </tr>
              )}
            </tbody>
          </table>
        </div>
      </section>
    </div>
  );
}
