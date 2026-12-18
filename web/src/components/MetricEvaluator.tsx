import { useEffect, useState } from "react";

import { api } from "../api";
import { formatValue } from "../format";
import { messageOf } from "./modes/shared";
import { BorderBeam, NumberTicker } from "./ui-kit/CraftworkMotion";
import { AttractButton, SmoothTabs } from "./ui-kit/KokonutUI";
import { PatternCraftSurface } from "./ui-kit/PatternCraftSurface";
import type {
  DatasetVersion,
  LibraryMetric,
  MetricDefinition,
  MetricEvaluationResponse,
  MetricKind,
} from "../types";

interface Props {
  metrics: LibraryMetric[];
  version: DatasetVersion | null;
  onRefresh: () => void;
}

export default function MetricEvaluator({ metrics, version, onRefresh }: Props) {
  const [tab, setTab] = useState<"evaluate" | "ratio">("evaluate");
  const [selectedMetricId, setSelectedMetricId] = useState("");
  const [groupBy, setGroupBy] = useState("");
  const [timeGrain, setTimeGrain] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [evalResult, setEvalResult] = useState<MetricEvaluationResponse | null>(null);
  const [revisions, setRevisions] = useState<(MetricDefinition & { formula: string })[]>([]);

  // Ratio / Mean KPI quick-builder state
  const [name, setName] = useState("");
  const [unit, setUnit] = useState("%");
  const [kind, setKind] = useState<MetricKind>("ratio");
  const [baseCol, setBaseCol] = useState("");
  const [denCol, setDenCol] = useState("");
  const [scale, setScale] = useState("100");
  const [dateCol, setDateCol] = useState("");

  useEffect(() => {
    setEvalResult(null);
    setRevisions([]);
    setError(null);
    if (metrics.length > 0 && !metrics.some((m) => m.id === selectedMetricId)) {
      setSelectedMetricId(metrics[0].id);
    }
  }, [metrics, version?.id]);

  useEffect(() => {
    if (!version) return;
    const nums = version.columns.filter((c) => c.dtype === "integer" || c.dtype === "float");
    const temps = version.columns.filter((c) => c.dtype === "date" || c.dtype === "datetime");
    setBaseCol(nums[0]?.id ?? "");
    setDenCol(nums[1]?.id ?? nums[0]?.id ?? "");
    setDateCol(temps[0]?.id ?? "");
  }, [version?.id]);

  async function handleEvaluate() {
    if (!version || !selectedMetricId) return;
    setBusy(true);
    setError(null);
    try {
      const [ev, revRes] = await Promise.all([
        api.evaluateMetric(selectedMetricId, {
          dataset_version: version.id,
          group_by: groupBy || null,
          time_grain: timeGrain || null,
        }),
        api.metricRevisions(selectedMetricId),
      ]);
      setEvalResult(ev);
      setRevisions(revRes.revisions);
    } catch (caught) {
      setError(messageOf(caught));
    } finally {
      setBusy(false);
    }
  }

  async function handleCreateExtended() {
    if (!version || !name.trim() || !baseCol) return;
    setBusy(true);
    setError(null);
    try {
      await api.saveMetric(
        {
          name: name.trim(),
          unit: unit.trim() || (kind === "ratio" ? "%" : "USD"),
          kind,
          base_column: baseCol,
          adjustments: [],
          denominator_column: kind === "ratio" ? denCol || null : null,
          denominator_adjustments: [],
          scale: kind === "ratio" ? Number(scale) || 1.0 : 1.0,
          date_column: dateCol || null,
        },
        version.id,
      );
      setName("");
      onRefresh();
      setTab("evaluate");
    } catch (caught) {
      setError(messageOf(caught));
    } finally {
      setBusy(false);
    }
  }

  const numericCols = (version?.columns ?? []).filter(
    (c) => c.dtype === "integer" || c.dtype === "float",
  );
  const groupCols = (version?.columns ?? []).filter(
    (c) => c.role === "dimension" || c.role === "temporal",
  );
  const temporalCols = (version?.columns ?? []).filter((c) => c.dtype === "date" || c.dtype === "datetime");

  return (
    <section className="panel result relative overflow-hidden spacer-top">
      <PatternCraftSurface variant="dashed-top-fade" opacity={0.18} />
      <div className="result__head relative z-10">
        <div>
          <h3>KPI Evaluator &amp; Ratio Builder</h3>
          <p className="muted small">
            Evaluate shared metrics directly on the active snapshot, inspect revision history, or
            define ratio &amp; mean KPIs.
          </p>
        </div>
        <SmoothTabs
          compact
          ariaLabel="Metric tools"
          value={tab}
          onChange={(id) => {
            setError(null);
            setTab(id as "evaluate" | "ratio");
          }}
          items={[
            { id: "evaluate", label: "Evaluate Snapshot" },
            { id: "ratio", label: "Ratio / Mean KPI" },
          ]}
        />
      </div>

      {error && <p className="error-text spacer-top-sm relative z-10">{error}</p>}

      {tab === "evaluate" ? (
        <div className="relative z-10 spacer-top-sm">
          {metrics.length === 0 ? (
            <p className="muted small">Define a shared metric above or switch to Ratio / Mean KPI.</p>
          ) : (
            <>
              <div className="field-row">
                <label className="field">
                  <span>Saved metric</span>
                  <select
                    value={selectedMetricId}
                    onChange={(e) => setSelectedMetricId(e.target.value)}
                    disabled={busy}
                  >
                    {metrics.map((m) => (
                      <option key={m.id} value={m.id}>
                        {m.name} (v{m.revision} · {m.formula})
                      </option>
                    ))}
                  </select>
                </label>
                <label className="field">
                  <span>Breakdown dimension (optional)</span>
                  <select
                    value={groupBy}
                    onChange={(e) => setGroupBy(e.target.value)}
                    disabled={!version || busy}
                  >
                    <option value="">Overall only</option>
                    {groupCols.map((c) => (
                      <option key={c.id} value={c.id}>
                        {c.name}
                      </option>
                    ))}
                  </select>
                </label>
                <label className="field">
                  <span>Time grain</span>
                  <select
                    value={timeGrain}
                    onChange={(e) => setTimeGrain(e.target.value)}
                    disabled={!version || busy}
                  >
                    <option value="">None</option>
                    <option value="day">Day</option>
                    <option value="week">Week</option>
                    <option value="month">Month</option>
                    <option value="quarter">Quarter</option>
                    <option value="year">Year</option>
                  </select>
                </label>
              </div>
              <div className="ask__actions">
                <AttractButton
                  type="button"
                  className="btn btn--primary"
                  disabled={!version || !selectedMetricId || busy}
                  onClick={() => void handleEvaluate()}
                >
                  {busy ? "Evaluating…" : "Evaluate metric"}
                </AttractButton>
              </div>

              {evalResult && (
                <div className="relative overflow-hidden rounded-lg border border-[var(--line)] bg-[var(--panel-raised)] p-4 spacer-top-sm">
                  <BorderBeam size={95} duration={8} />
                  <div className="result__head">
                    <div>
                      <strong>{evalResult.metric.name}</strong>
                      <div className="mono small muted">{evalResult.formula}</div>
                    </div>
                    <div className="metric-card__value">
                      {typeof evalResult.overall_value === "number" ? (
                        <>
                          <NumberTicker
                            value={evalResult.overall_value}
                            decimalPlaces={Number.isInteger(evalResult.overall_value) ? 0 : 2}
                          />{" "}
                          <span className="small muted">{evalResult.metric.unit}</span>
                        </>
                      ) : (
                        "—"
                      )}
                    </div>
                  </div>

                  {evalResult.breakdown && evalResult.breakdown.rows.length > 0 && (
                    <div className="table-wrap spacer-top-sm">
                      <table className="grid">
                        <thead>
                          <tr>
                            {evalResult.breakdown.columns.map((c) => (
                              <th key={c}>{c}</th>
                            ))}
                          </tr>
                        </thead>
                        <tbody>
                          {evalResult.breakdown.rows.map((row, idx) => (
                            <tr key={idx}>
                              {row.map((cell, ci) => (
                                <td key={ci} className={typeof cell === "number" ? "num" : ""}>
                                  {formatValue(cell)}
                                </td>
                              ))}
                            </tr>
                          ))}
                        </tbody>
                      </table>
                    </div>
                  )}

                  {revisions.length > 0 && (
                    <details className="evidence spacer-top-sm">
                      <summary>Revision history ({revisions.length})</summary>
                      <ul className="notes">
                        {revisions.map((r) => (
                          <li key={r.revision}>
                            <span className="chip">rev {r.revision}</span>{" "}
                            <span className="mono small">{r.formula}</span> ({r.unit})
                          </li>
                        ))}
                      </ul>
                    </details>
                  )}

                  {evalResult.overall_sql && (
                    <details className="evidence">
                      <summary>Executed parameterized SQL</summary>
                      <pre className="sql">{evalResult.overall_sql}</pre>
                    </details>
                  )}
                </div>
              )}
            </>
          )}
        </div>
      ) : (
        <div className="relative z-10 spacer-top-sm">
          <div className="field-row">
            <label className="field">
              <span>Metric type</span>
              <select value={kind} onChange={(e) => setKind(e.target.value as MetricKind)} disabled={busy}>
                <option value="ratio">Ratio / Rate (SUM num / SUM den)</option>
                <option value="mean">Average (AVG column)</option>
                <option value="additive">Additive sum (SUM column)</option>
              </select>
            </label>
            <label className="field">
              <span>Name</span>
              <input
                className="text-input"
                value={name}
                onChange={(e) => setName(e.target.value)}
                placeholder={kind === "ratio" ? "Profit margin" : "Average order value"}
                disabled={!version || busy}
              />
            </label>
            <label className="field">
              <span>Unit</span>
              <input
                className="text-input"
                value={unit}
                onChange={(e) => setUnit(e.target.value)}
                placeholder={kind === "ratio" ? "%" : "USD"}
                disabled={!version || busy}
              />
            </label>
          </div>
          <div className="field-row">
            <label className="field">
              <span>{kind === "ratio" ? "Numerator column" : "Measure column"}</span>
              <select value={baseCol} onChange={(e) => setBaseCol(e.target.value)} disabled={!version || busy}>
                {numericCols.map((c) => (
                  <option key={c.id} value={c.id}>
                    {c.name}
                  </option>
                ))}
              </select>
            </label>
            {kind === "ratio" && (
              <>
                <label className="field">
                  <span>Denominator column</span>
                  <select value={denCol} onChange={(e) => setDenCol(e.target.value)} disabled={!version || busy}>
                    {numericCols.map((c) => (
                      <option key={c.id} value={c.id}>
                        {c.name}
                      </option>
                    ))}
                  </select>
                </label>
                <label className="field">
                  <span>Scale multiplier</span>
                  <input
                    className="text-input"
                    type="number"
                    step="any"
                    min="0.001"
                    value={scale}
                    onChange={(e) => setScale(e.target.value)}
                    disabled={!version || busy}
                  />
                </label>
              </>
            )}
            <label className="field">
              <span>Reporting date (optional)</span>
              <select value={dateCol} onChange={(e) => setDateCol(e.target.value)} disabled={!version || busy}>
                <option value="">Any temporal column</option>
                {temporalCols.map((c) => (
                  <option key={c.id} value={c.id}>
                    {c.name}
                  </option>
                ))}
              </select>
            </label>
          </div>
          <div className="ask__actions">
            <AttractButton
              type="button"
              className="btn btn--primary"
              disabled={!version || !name.trim() || !baseCol || busy}
              onClick={() => void handleCreateExtended()}
            >
              {busy ? "Saving…" : "Save KPI definition"}
            </AttractButton>
          </div>
        </div>
      )}
    </section>
  );
}
