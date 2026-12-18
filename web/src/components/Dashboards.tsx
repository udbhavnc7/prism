import { MetricEvidence } from "./MetricEvidence";
import { useCallback, useEffect, useState } from "react";
import type { FormEvent } from "react";

import { api, ApiError } from "../api";
import { formatValue, labelFor, shortHash } from "../format";
import DashboardMetric from "./DashboardMetric";
import ChartView from "./ChartView";
import { NumberTicker, ShineBorder } from "./ui-kit/CraftworkMotion";
import { NeatMeshBanner } from "./ui-kit/NeatMeshBanner";
import { PatternCraftSurface } from "./ui-kit/PatternCraftSurface";
import type {
  AnalysisPlan,
  ChartSpec,
  Dashboard,
  DashboardBundle,
  DatasetVersion,
  DashboardChartEntry,
  ResultArtifact,
} from "../types";

const CHART_TYPES: { value: ChartSpec["type"]; label: string }[] = [
  { value: "bar", label: "Bar" },
  { value: "line", label: "Line" },
  { value: "scatter", label: "Scatter" },
  { value: "histogram", label: "Histogram" },
  { value: "table", label: "Table" },
];

const MAX_PREVIEW_ROWS = 50;

function messageOf(error: unknown): string {
  if (error instanceof ApiError || error instanceof Error) return error.message;
  return String(error);
}

interface Draft {
  type: ChartSpec["type"];
  x: string;
  y: string[];
  series: string;
  title: string;
  note: string;
}

function draftFor(entry: DashboardChartEntry): Draft {
  const chart = entry.item.chart;
  const columns = entry.result?.columns ?? [];
  return {
    type: chart.type,
    x: chart.x ?? "",
    y: chart.y.length ? chart.y : columns.slice(1),
    series: chart.series ?? "",
    title: entry.item.title,
    note: entry.item.note ?? "",
  };
}

function DashboardTable({
  result,
  plan,
}: {
  result: ResultArtifact;
  plan: AnalysisPlan | null;
}) {
  const rows = result.rows.slice(0, MAX_PREVIEW_ROWS);
  return (
    <>
      <div className="table-wrap dash-table">
        <table className="grid">
          <thead>
            <tr>
              {result.columns.map((column) => (
                <th key={column}>{labelFor(column, null, plan)}</th>
              ))}
            </tr>
          </thead>
          <tbody>
            {rows.map((row, rowIndex) => (
              <tr key={rowIndex}>
                {result.columns.map((column, cellIndex) => (
                  <td
                    key={column}
                    className={typeof row[cellIndex] === "number" ? "num" : ""}
                  >
                    {formatValue(row[cellIndex])}
                  </td>
                ))}
              </tr>
            ))}
          </tbody>
        </table>
      </div>
      {result.rows.length > MAX_PREVIEW_ROWS && (
        <p className="muted small">
          Showing the first {MAX_PREVIEW_ROWS} of {result.row_count.toLocaleString()} rows.
        </p>
      )}
    </>
  );
}

export default function Dashboards({ onReplay, version }: { onReplay: (id: string) => void; version: DatasetVersion | null }) {
  const [dashboards, setDashboards] = useState<Dashboard[] | null>(null);
  const [selectedId, setSelectedId] = useState<string | null>(null);
  const [bundle, setBundle] = useState<DashboardBundle | null>(null);
  const [loading, setLoading] = useState(false);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [notice, setNotice] = useState<string | null>(null);
  const [confirmDeleteDash, setConfirmDeleteDash] = useState(false);
  const [confirmRemoveItemId, setConfirmRemoveItemId] = useState<string | null>(null);
  const [name, setName] = useState("");
  const [description, setDescription] = useState("");
  const [editingId, setEditingId] = useState<string | null>(null);
  const [draft, setDraft] = useState<Draft | null>(null);

  const loadList = useCallback(async () => {
    try {
      const data = await api.dashboards();
      setDashboards(data.dashboards);
      setSelectedId((current) =>
        current && data.dashboards.some((dashboard) => dashboard.id === current)
          ? current
          : (data.dashboards[0]?.id ?? null),
      );
    } catch (caught) {
      setError(messageOf(caught));
      setDashboards([]);
    }
  }, []);

  useEffect(() => {
    void loadList();
  }, [loadList]);

  useEffect(() => {
    setEditingId(null);
    setDraft(null);
    if (!selectedId) {
      setBundle(null);
      return;
    }

    let cancelled = false;
    setLoading(true);
    setError(null);
    api
      .dashboard(selectedId)
      .then((data) => {
        if (!cancelled) setBundle(data);
      })
      .catch((caught) => {
        if (!cancelled) {
          setError(messageOf(caught));
          setBundle(null);
        }
      })
      .finally(() => {
        if (!cancelled) setLoading(false);
      });

    return () => {
      cancelled = true;
    };
  }, [selectedId]);

  async function handleCreate(event: FormEvent) {
    event.preventDefault();
    const trimmed = name.trim();
    if (!trimmed) return;

    setBusy(true);
    setError(null);
    setNotice(null);
    try {
      const created = await api.createDashboard({
        name: trimmed,
        description: description.trim() || null,
      });
      setDashboards((current) => [...(current ?? []), created]);
      setSelectedId(created.id);
      setName("");
      setDescription("");
      setNotice(`Created "${created.name}". Pin an executed analysis to fill it.`);
    } catch (caught) {
      setError(messageOf(caught));
    } finally {
      setBusy(false);
    }
  }

  async function handleDelete() {
    if (!bundle) return;
    const target = bundle.dashboard;
    setBusy(true);
    setError(null);
    setNotice(null);
    try {
      await api.deleteDashboard(target.id);
      const remaining = (dashboards ?? []).filter(
        (dashboard) => dashboard.id !== target.id,
      );
      setDashboards(remaining);
      setSelectedId(remaining[0]?.id ?? null);
      setBundle(null);
      setConfirmDeleteDash(false);
      setNotice(`Deleted "${target.name}".`);
    } catch (caught) {
      setError(messageOf(caught));
    } finally {
      setBusy(false);
    }
  }

  function startEdit(entry: DashboardChartEntry) {
    setEditingId(entry.item.id);
    setDraft(draftFor(entry));
    setError(null);
    setNotice(null);
  }

  function cancelEdit() {
    setEditingId(null);
    setDraft(null);
  }

  function toggleValueColumn(column: string) {
    setDraft((current) =>
      current
        ? {
            ...current,
            y: current.y.includes(column)
              ? current.y.filter((value) => value !== column)
              : [...current.y, column],
          }
        : current,
    );
  }

  async function saveEdit(entry: DashboardChartEntry) {
    if (!bundle || !draft) return;
    const columns = entry.result?.columns ?? [];
    if (draft.type !== "table" && draft.y.length === 0) {
      setError("Choose at least one value column for the chart.");
      return;
    }

    const chart: ChartSpec = {
      type: draft.type,
      x: draft.type === "table" ? null : draft.x || null,
      y: draft.type === "table" ? columns : draft.y,
      series: draft.type === "table" ? null : draft.series || null,
      title: draft.title.trim() || entry.item.chart.title,
      rationale:
        "Edited by the analyst on the dashboard; the numbers are unchanged from the " +
        "executed result.",
    };

    setBusy(true);
    setError(null);
    setNotice(null);
    try {
      const updated = await api.editDashboardItem(bundle.dashboard.id, entry.item.id, {
        chart,
        note: draft.note.trim(),
      });
      setBundle(updated);
      setEditingId(null);
      setDraft(null);
      setNotice("Chart presentation saved. The executed numbers are unchanged.");
    } catch (caught) {
      setError(messageOf(caught));
    } finally {
      setBusy(false);
    }
  }

  async function removeItem(entry: DashboardChartEntry) {
    if (!bundle) return;
    setBusy(true);
    setError(null);
    setNotice(null);
    try {
      const updated = await api.removeDashboardItem(bundle.dashboard.id, entry.item.id);
      setBundle(updated);
      setDashboards((current) => current?.map((dashboard) =>
        dashboard.id === updated.dashboard.id ? updated.dashboard : dashboard
      ) ?? null);
      setConfirmRemoveItemId(null);
      setNotice("Chart removed from the dashboard.");
    } catch (caught) {
      setError(messageOf(caught));
    } finally {
      setBusy(false);
    }
  }

  const selectedDashboard = bundle?.dashboard ?? null;

  return (
    <>
      <section className="dashboard-intro dashboard-intro--ambient relative overflow-hidden">
        <NeatMeshBanner opacity={0.85} speed={2.2} />
        <PatternCraftSurface variant="dot-matrix-fade" opacity={0.25} />
        <ShineBorder borderWidth={1} duration={16} />
        <div className="relative z-10">
          <h1>Saved dashboards</h1>
          <p>Collect charts from your analyses and inspect the evidence behind each one.</p>
        </div>
        {dashboards && (
          <dl className="dashboard-counts relative z-10">
            <div>
              <dt>Dashboards</dt>
              <dd><NumberTicker value={dashboards.length} /></dd>
            </div>
            <div>
              <dt>Pinned charts</dt>
              <dd><NumberTicker value={dashboards.reduce((sum, board) => sum + board.items.length, 0)} /></dd>
            </div>
          </dl>
        )}
        {error && <p className="error-text relative z-10">{error}</p>}
        {notice && <p className="notice-text relative z-10">{notice}</p>}
      </section>

      {dashboards === null ? (
        <section className="panel">
          <p className="muted small">Loading dashboards…</p>
        </section>
      ) : (
        <section className="panel">
          <div className="dashboard-layout">
            <aside className="dashboard-side">
              <h3>Your dashboards</h3>
              <ul className="dashboard-list">
                {dashboards.map((dashboard) => (
                  <li key={dashboard.id}>
                    <button
                      className={
                        dashboard.id === selectedId
                          ? "dashboard-list__item dashboard-list__item--active"
                          : "dashboard-list__item"
                      }
                      onClick={() => {
                        setNotice(null);
                        setSelectedId(dashboard.id);
                      }}
                    >
                      <span className="dashboard-list__name">{dashboard.name}</span>
                      <span className="muted small">
                        {dashboard.items.length} chart
                        {dashboard.items.length === 1 ? "" : "s"}
                      </span>
                    </button>
                  </li>
                ))}
                {dashboards.length === 0 && (
                  <li className="muted small">No dashboards yet.</li>
                )}
              </ul>

              <form className="dashboard-create" onSubmit={handleCreate}>
                <h3>New dashboard</h3>
                <label className="field">
                  <span>Name</span>
                  <input
                    className="text-input"
                    value={name}
                    disabled={busy}
                    placeholder="e.g. Revenue review"
                    onChange={(event) => setName(event.target.value)}
                  />
                </label>
                <label className="field">
                  <span>Description (optional)</span>
                  <input
                    className="text-input"
                    value={description}
                    disabled={busy}
                    placeholder="What this view answers"
                    onChange={(event) => setDescription(event.target.value)}
                  />
                </label>
                <button
                  className="btn btn--primary btn--block"
                  type="submit"
                  disabled={busy || !name.trim()}
                >
                  Create dashboard
                </button>
              </form>
            </aside>

            <div className="dashboard-detail">
              {loading ? (
                <p className="muted small">Loading dashboard…</p>
              ) : selectedDashboard ? (
                <>
                  <div className="dashboard-head">
                    <div>
                      <h2>{selectedDashboard.name}</h2>
                      <p className="muted small">
                        {selectedDashboard.description || "No description."}
                      </p>
                      <p className="muted small">
                        {selectedDashboard.items.length} chart
                        {selectedDashboard.items.length === 1 ? "" : "s"} · updated{" "}
                        {new Date(selectedDashboard.updated_at).toLocaleString()}
                      </p>
                    </div>
                    {confirmDeleteDash ? (
                      <div className="row-wrap">
                        <button
                          className="btn btn--danger btn--small"
                          onClick={handleDelete}
                          disabled={busy}
                        >
                          Confirm delete
                        </button>
                        <button
                          className="btn btn--ghost btn--small"
                          onClick={() => setConfirmDeleteDash(false)}
                        >
                          Cancel
                        </button>
                      </div>
                    ) : (
                      <button
                        className="btn btn--danger btn--small"
                        onClick={() => setConfirmDeleteDash(true)}
                        disabled={busy}
                      >
                        Delete dashboard
                      </button>
                    )}
                  </div>

                  <DashboardMetric key={selectedDashboard.id + version?.id} version={version} board={selectedDashboard.id}
                    onPinned={updated => {
                      setBundle(current => current?.dashboard.id === updated.dashboard.id ? updated : current);
                      setDashboards(current => current?.map(d => d.id === updated.dashboard.id ? updated.dashboard : d) ?? null);
                    }} />
                  {bundle && bundle.charts.length === 0 ? (
                    <div className="notice">
                      <p className="muted small">
                        This dashboard is empty. Run an analysis in AI Analyst, then use
                        <strong> Pin to dashboard</strong> on its result.
                      </p>
                    </div>
                  ) : (
                    <div className="dash-grid">
                      {bundle?.charts.map((entry) => {
                        const item = entry.item;
                        const result = entry.result;
                        const analysis = entry.analysis;
                        const plan = analysis?.plan ?? null;
                        const isEditing = editingId === item.id && draft !== null;

                        return (
                          <article className="dash-card" key={item.id}>
                            <div className="dash-card__head">
                              <h3 className="dash-card__title">{item.title}</h3>
                              <span className="chip chip--accent">{item.chart.type}</span>
                              {item.edited && (
                                <span className="chip chip--warn">edited</span>
                              )}
                            </div>
                            {plan?.metric && <MetricEvidence metric={plan.metric} />}
                            {item.note && <p className="dash-card__note">{item.note}</p>}

                            {isEditing && draft ? (
                              <div className="chart-editor">
                                <div className="field-row">
                                  <label className="field">
                                    <span>Chart type</span>
                                    <select
                                      value={draft.type}
                                      disabled={busy}
                                      onChange={(event) =>
                                        setDraft({
                                          ...draft,
                                          type: event.target.value as ChartSpec["type"],
                                        })
                                      }
                                    >
                                      {CHART_TYPES.map((type) => (
                                        <option key={type.value} value={type.value}>
                                          {type.label}
                                        </option>
                                      ))}
                                      {!CHART_TYPES.some(
                                        (type) => type.value === draft.type,
                                      ) && (
                                        <option value={draft.type} disabled>
                                          {draft.type} (not editable here)
                                        </option>
                                      )}
                                    </select>
                                  </label>
                                  <label className="field">
                                    <span>Title</span>
                                    <input
                                      className="text-input"
                                      value={draft.title}
                                      disabled={busy}
                                      onChange={(event) =>
                                        setDraft({ ...draft, title: event.target.value })
                                      }
                                    />
                                  </label>
                                </div>

                                {draft.type !== "table" && (
                                  <div className="field-row">
                                    <label className="field">
                                      <span>X axis</span>
                                      <select
                                        value={draft.x}
                                        disabled={busy}
                                        onChange={(event) =>
                                          setDraft({ ...draft, x: event.target.value })
                                        }
                                      >
                                        <option value="">(none)</option>
                                        {(result?.columns ?? []).map((column) => (
                                          <option key={column} value={column}>
                                            {labelFor(column, null, plan)}
                                          </option>
                                        ))}
                                      </select>
                                    </label>
                                    <label className="field">
                                      <span>Series (optional)</span>
                                      <select
                                        value={draft.series}
                                        disabled={busy}
                                        onChange={(event) =>
                                          setDraft({
                                            ...draft,
                                            series: event.target.value,
                                          })
                                        }
                                      >
                                        <option value="">(none)</option>
                                        {(result?.columns ?? []).map((column) => (
                                          <option key={column} value={column}>
                                            {labelFor(column, null, plan)}
                                          </option>
                                        ))}
                                      </select>
                                    </label>
                                  </div>
                                )}

                                {draft.type !== "table" && (
                                  <fieldset className="y-picker">
                                    <legend>Value columns</legend>
                                    {(result?.columns ?? []).map((column) => (
                                      <label key={column}>
                                        <input
                                          type="checkbox"
                                          checked={draft.y.includes(column)}
                                          disabled={busy}
                                          onChange={() => toggleValueColumn(column)}
                                        />
                                        {labelFor(column, null, plan)}
                                      </label>
                                    ))}
                                  </fieldset>
                                )}

                                <label className="field">
                                  <span>Note (optional)</span>
                                  <input
                                    className="text-input"
                                    value={draft.note}
                                    disabled={busy}
                                    placeholder="A caveat or reading aid"
                                    onChange={(event) =>
                                      setDraft({ ...draft, note: event.target.value })
                                    }
                                  />
                                </label>

                                <div className="ask__actions">
                                  <button
                                    className="btn btn--primary"
                                    onClick={() => saveEdit(entry)}
                                    disabled={busy}
                                  >
                                    {busy ? "Saving…" : "Save chart"}
                                  </button>
                                  <button
                                    className="btn btn--ghost"
                                    onClick={cancelEdit}
                                    disabled={busy}
                                  >
                                    Cancel
                                  </button>
                                </div>
                              </div>
                            ) : result ? (
                              <>
                                <ChartView
                                  chart={item.chart}
                                  result={result}
                                  version={null}
                                  plan={plan}
                                />
                                {item.chart.type === "table" && (
                                  <DashboardTable result={result} plan={plan} />
                                )}
                                <p className="rationale">
                                  {item.chart.rationale ||
                                    "The chart re-presents the executed result."}
                                </p>
                              </>
                            ) : (
                              <p className="muted small">
                                The executed result behind this chart is no longer
                                available.
                              </p>
                            )}

                            {!isEditing && (
                              <div className="dash-card__actions">
                                <button className="btn btn--soft btn--small" onClick={() => onReplay(item.analysis_id)}>Replay &amp; compare</button>
                                <button
                                  className="btn btn--soft btn--small"
                                  onClick={() => startEdit(entry)}
                                  disabled={busy || !result}
                                >
                                  Edit chart
                                </button>
                                {confirmRemoveItemId === item.id ? (
                                  <>
                                    <button
                                      className="btn btn--danger btn--small"
                                      onClick={() => void removeItem(entry)}
                                      disabled={busy}
                                    >
                                      Confirm remove
                                    </button>
                                    <button
                                      className="btn btn--ghost btn--small"
                                      onClick={() => setConfirmRemoveItemId(null)}
                                    >
                                      Cancel
                                    </button>
                                  </>
                                ) : (
                                  <button
                                    className="btn btn--danger btn--small"
                                    onClick={() => setConfirmRemoveItemId(item.id)}
                                    disabled={busy}
                                  >
                                    Remove
                                  </button>
                                )}
                              </div>
                            )}

                            <details className="evidence">
                              <summary>Evidence</summary>
                              <dl className="kv-list">
                                <div className="kv">
                                  <dt>Analysis</dt>
                                  <dd className="mono break">{item.analysis_id}</dd>
                                </div>
                                <div className="kv">
                                  <dt>Dataset version</dt>
                                  <dd className="mono break">{item.dataset_version}</dd>
                                </div>
                                {result && (
                                  <>
                                    <div className="kv">
                                      <dt>Rows returned</dt>
                                      <dd>{result.row_count.toLocaleString()}</dd>
                                    </div>
                                    <div className="kv">
                                      <dt>Dataset hash</dt>
                                      <dd className="mono">
                                        {shortHash(result.dataset_hash)}
                                      </dd>
                                    </div>
                                    <div className="kv">
                                      <dt>Plan hash</dt>
                                      <dd className="mono">
                                        {shortHash(result.plan_hash)}
                                      </dd>
                                    </div>
                                  </>
                                )}
                              </dl>
                              {analysis?.sql && <pre className="sql">{analysis.sql}</pre>}
                            </details>
                          </article>
                        );
                      })}
                    </div>
                  )}
                </>
              ) : (
                <div className="notice">
                  <p className="muted small">
                    Create a dashboard, then pin an executed analysis from AI Analyst.
                  </p>
                </div>
              )}
            </div>
          </div>
        </section>
      )}
    </>
  );
}
