import { useEffect, useState } from "react";
import type { EChartsOption } from "echarts";

import { api } from "../api";
import { formatValue } from "../format";
import EChartBox from "./EChartBox";
import { BorderBeam } from "./ui-kit/CraftworkMotion";
import { AttractButton } from "./ui-kit/KokonutUI";
import { PatternCraftSurface } from "./ui-kit/PatternCraftSurface";
import type {
  AdjustmentMode,
  DatasetVersion,
  ScenarioAgg,
  ScenarioBundle,
  ScenarioPlan,
  ScenarioProposal,
} from "../types";
import {
  Evidence,
  Metric,
  NoteList,
  ProposalNotes,
  Refusal,
  RunHistory,
  Warnings,
  messageOf,
  pollJob,
  stateChipClass,
} from "./modes/shared";

const NUMERIC = new Set(["integer", "float"]);
const AGGS: ScenarioAgg[] = ["sum", "mean", "median", "min", "max", "count"];
const MODES: { value: AdjustmentMode; label: string }[] = [
  { value: "pct", label: "Percent change" },
  { value: "absolute", label: "Absolute change" },
];
const MAX_ROWS = 80;

interface Props {
  version: DatasetVersion | null;
}

export default function Scenarios({ version }: Props) {
  const [measure, setMeasure] = useState("");
  const [aggregation, setAggregation] = useState("");
  const [groups, setGroups] = useState<string[]>([]);
  const [adjustValue, setAdjustValue] = useState("");
  const [adjustMode, setAdjustMode] = useState<AdjustmentMode>("pct");
  const [limit, setLimit] = useState("");
  const [proposal, setProposal] = useState<ScenarioProposal | null>(null);
  const [bundle, setBundle] = useState<ScenarioBundle | null>(null);
  const [history, setHistory] = useState<{ id: string; created_at: string }[]>([]);
  const [busy, setBusy] = useState(false);
  const [jobState, setJobState] = useState<string | null>(null);
  const [activeJobId, setActiveJobId] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    setProposal(null);
    setBundle(null);
    setJobState(null);
    setError(null);
    setGroups([]);
    void api
      .scenarios()
      .then((data) => setHistory(data.runs))
      .catch(() => setHistory([]));
  }, [version?.id]);

  async function refreshHistory() {
    try {
      setHistory((await api.scenarios()).runs);
    } catch {
      // History is optional.
    }
  }

  function toggleGroup(id: string) {
    setGroups((current) =>
      current.includes(id) ? current.filter((item) => item !== id) : [...current, id],
    );
  }

  async function handlePreview() {
    if (!version) return;
    setError(null);
    setBusy(true);
    setBundle(null);
    setJobState(null);
    try {
      setProposal(
        await api.previewScenario({
          dataset_version: version.id,
          measure_column: measure || null,
          aggregation: aggregation || null,
          group_by: groups.length ? groups : null,
          adjustment: adjustValue
            ? {
                column: measure || measures[0]?.id || "",
                mode: adjustMode,
                // Percent adjustments are stored as fractions (10% -> 0.1).
                value: adjustMode === "pct" ? Number(adjustValue) / 100 : Number(adjustValue),
              }
            : null,
          limit: limit ? Number(limit) : null,
        }),
      );
    } catch (caught) {
      setError(messageOf(caught));
    } finally {
      setBusy(false);
    }
  }

  async function handleRun(plan: ScenarioPlan) {
    if (!version) return;
    setError(null);
    setBusy(true);
    setBundle(null);
    setJobState("QUEUED");
    try {
      const submission = await api.submitScenario({ dataset_version: version.id, plan });
      if (submission.outcome !== "job" || !submission.job_id || !submission.scenario_run_id) {
        throw new Error(submission.reason ?? submission.question ?? "The scenario was refused.");
      }
      setActiveJobId(submission.job_id);
      await pollJob(submission.job_id, setJobState, "scenario");
      setBundle(await api.scenario(submission.scenario_run_id));
      await refreshHistory();
    } catch (caught) {
      setError(messageOf(caught));
    } finally {
      setActiveJobId(null);
      setBusy(false);
    }
  }

  async function handleOpen(runId: string) {
    setError(null);
    setBusy(true);
    setProposal(null);
    try {
      setBundle(await api.scenario(runId));
    } catch (caught) {
      setError(messageOf(caught));
    } finally {
      setBusy(false);
    }
  }

  const measures =
    version?.columns.filter((c) => NUMERIC.has(c.dtype) && c.role !== "identifier") ?? [];
  const groupCandidates = version?.columns.filter((c) => c.role === "dimension") ?? [];
  const nameOf = (id: string | null) =>
    id ? version?.columns.find((c) => c.id === id)?.name ?? id : "—";

  return (
    <>
      <section className="panel ask">
        <h2>What-if scenario</h2>
        <p className="muted small">
          A scenario is not a prediction or a causal model. PRISM recomputes one grouped
          aggregation on the data as-is and again after one explicit, uniform adjustment to a
          measure, then reports the difference. Assumptions are always stated.
        </p>
        <div className="field-row">
          <label className="field">
            <span>Measure</span>
            <select value={measure} onChange={(e) => setMeasure(e.target.value)} disabled={!version || busy}>
              <option value="">Auto</option>
              {measures.map((c) => (
                <option key={c.id} value={c.id}>
                  {c.name}
                </option>
              ))}
            </select>
          </label>
          <label className="field">
            <span>Aggregation</span>
            <select value={aggregation} onChange={(e) => setAggregation(e.target.value)} disabled={!version || busy}>
              <option value="">Auto</option>
              {AGGS.map((agg) => (
                <option key={agg} value={agg}>
                  {agg}
                </option>
              ))}
            </select>
          </label>
          <label className="field">
            <span>Report at most</span>
            <input
              className="text-input"
              type="number"
              min="1"
              value={limit}
              placeholder="bounded default"
              onChange={(e) => setLimit(e.target.value)}
              disabled={!version || busy}
            />
          </label>
        </div>
        <label className="ask__label">Group by</label>
        <div className="chips">
          {groupCandidates.length === 0 && <span className="muted small">No dimension columns.</span>}
          {groupCandidates.map((column) => (
            <button
              key={column.id}
              type="button"
              className={groups.includes(column.id) ? "chip chip--accent" : "chip"}
              onClick={() => toggleGroup(column.id)}
              disabled={busy}
            >
              {column.name}
            </button>
          ))}
        </div>
        <div className="field-row">
          <label className="field">
            <span>Adjustment {adjustMode === "pct" ? "(%)" : "(absolute)"}</span>
            <input
              className="text-input"
              type="number"
              step="0.01"
              value={adjustValue}
              placeholder="e.g. 10"
              onChange={(e) => setAdjustValue(e.target.value)}
              disabled={!version || busy}
            />
          </label>
          <label className="field">
            <span>Adjustment type</span>
            <select
              value={adjustMode}
              onChange={(e) => setAdjustMode(e.target.value as AdjustmentMode)}
              disabled={!version || busy}
            >
              {MODES.map((mode) => (
                <option key={mode.value} value={mode.value}>
                  {mode.label}
                </option>
              ))}
            </select>
          </label>
        </div>
        <div className="ask__actions">
          <button className="btn btn--soft" onClick={() => void handlePreview()} disabled={!version || busy}>
            Preview scenario plan
          </button>
          {jobState && <span className={stateChipClass(jobState)}>{jobState}</span>}
          {activeJobId && jobState && !["SUCCEEDED", "FAILED", "CANCELLED"].includes(jobState) && (
            <button className="btn btn--danger btn--small" onClick={() => void api.cancelJob(activeJobId).catch(() => {})}>Cancel</button>
          )}
        </div>
      </section>

      {proposal && proposal.outcome !== "plan" && (
        <Refusal
          outcome={proposal.outcome}
          reason={proposal.reason}
          question={proposal.question}
          noun="scenario"
        />
      )}

      {proposal?.plan && (
        <section className="panel">
          <div className="result__head">
            <h3>Proposed scenario</h3>
            <span className="muted">— nothing has been executed yet</span>
          </div>
          <dl className="kv-list">
            <div className="kv">
              <dt>Measure</dt>
              <dd>{nameOf(proposal.plan.measure_column)}</dd>
            </div>
            <div className="kv">
              <dt>Aggregation</dt>
              <dd className="mono">{proposal.plan.aggregation}</dd>
            </div>
            <div className="kv">
              <dt>Grouped by</dt>
              <dd>{proposal.plan.group_by.map(nameOf).join(", ") || "all rows"}</dd>
            </div>
            <div className="kv">
              <dt>Adjustment</dt>
              <dd>
                {proposal.plan.adjustment
                  ? `${
                      proposal.plan.adjustment.mode === "pct"
                        ? `${(proposal.plan.adjustment.value * 100).toLocaleString(undefined, { maximumFractionDigits: 2 })}%`
                        : formatValue(proposal.plan.adjustment.value)
                    } on ${nameOf(proposal.plan.adjustment.column)}`
                  : "—"}
              </dd>
            </div>
          </dl>
          <ProposalNotes {...proposal} />
          <div className="ask__actions">
            <AttractButton
              type="button"
              className="btn btn--primary"
              onClick={() => void handleRun(proposal.plan as ScenarioPlan)}
              disabled={busy}
            >
              {busy ? "Computing…" : "Run this scenario"}
            </AttractButton>
          </div>
        </section>
      )}

      {error && (
        <section className="panel error">
          <strong>Error:</strong> {error}
        </section>
      )}

      {bundle?.run && <ScenarioReport bundle={bundle} version={version} />}
      <RunHistory runs={history} onOpen={(id) => void handleOpen(id)} label="scenario" />
    </>
  );
}

function ScenarioReport({ bundle, version }: { bundle: ScenarioBundle; version: DatasetVersion | null }) {
  const { run, evidence } = bundle;
  const manifest = run.manifest;
  const names = run.group_names.length
    ? run.group_names
    : run.group_columns.map((id) => version?.columns.find((c) => c.id === id)?.name ?? id);
  const nameOf = (id: string | null) =>
    id ? version?.columns.find((c) => c.id === id)?.name ?? id : id ?? "—";

  return (
    <section className="panel result relative overflow-hidden">
      <PatternCraftSurface variant="dashed-top-fade" opacity={0.18} />
      <BorderBeam size={110} duration={9} />
      <div className="result__head relative z-10">
        <h2>What-if scenario</h2>
        {manifest && <span className="chip chip--accent">{manifest.aggregation}</span>}
        {manifest && <span className="chip">{nameOf(manifest.measure_column)}</span>}
      </div>

      {run.explanation && <p className="explanation">{run.explanation}</p>}

      {manifest && (
        <div className="metric-grid">
          <Metric label="Groups" value={formatValue(manifest.groups)} />
          <Metric label="Rows scanned" value={formatValue(manifest.rows_scanned)} />
          <Metric
            label="Adjustment"
            value={
              manifest.adjustment_mode === "pct"
                ? `${(manifest.adjustment_value * 100).toLocaleString(undefined, { maximumFractionDigits: 2 })}%`
                : formatValue(manifest.adjustment_value)
            }
            sub={nameOf(manifest.adjustment_column)}
          />
          <Metric label="Aggregation" value={manifest.aggregation} />
        </div>
      )}

      {run.rows.length > 0 && (
        <EChartBox
          height={290}
          className="chart chart--compact"
          buildOption={(colors): EChartsOption => {
            const topRows = run.rows.slice(0, 15);
            const labels = topRows.map((r) =>
              r.group.length ? r.group.map((g) => String(g ?? "—")).join(" · ") : "all rows",
            );
            return {
              title: {
                text: `Base vs What-if scenario (${nameOf(manifest?.measure_column ?? null)})`,
                textStyle: { color: colors.ink, fontSize: 13, fontWeight: 600 },
                left: 8,
                top: 4,
              },
              tooltip: {
                trigger: "axis",
                axisPointer: { type: "shadow" },
                backgroundColor: colors.panelRaised,
                borderColor: colors.line,
                textStyle: { color: colors.ink, fontSize: 12 },
              },
              legend: { data: ["Base", "Scenario"], right: 12, top: 4, textStyle: { color: colors.muted } },
              grid: { left: 64, right: 20, top: 44, bottom: 48 },
              xAxis: {
                type: "category",
                data: labels,
                axisLabel: { color: colors.muted, fontSize: 11, rotate: labels.length > 6 ? 20 : 0 },
              },
              yAxis: {
                type: "value",
                axisLabel: { color: colors.muted, fontSize: 11 },
                splitLine: { lineStyle: { color: colors.line } },
              },
              series: [
                {
                  name: "Base",
                  type: "bar",
                  data: topRows.map((r) => r.base),
                  itemStyle: { color: colors.palette[1] ?? colors.muted, borderRadius: [4, 4, 0, 0] },
                },
                {
                  name: "Scenario",
                  type: "bar",
                  data: topRows.map((r) => r.scenario),
                  itemStyle: { color: colors.accent, borderRadius: [4, 4, 0, 0] },
                },
              ],
            };
          }}
        />
      )}

      <h3 className="spacer-top">Base vs scenario</h3>
      {run.rows.length === 0 ? (
        <p className="muted">No groups were produced from this dataset version.</p>
      ) : (
        <>
          <p className="muted small">
            Showing {Math.min(run.rows.length, MAX_ROWS)} of {run.rows.length} groups.
          </p>
          <div className="table-wrap">
            <table className="grid">
              <thead>
                <tr>
                  {names.map((name, index) => (
                    <th key={index}>{name}</th>
                  ))}
                  <th className="num">Base</th>
                  <th className="num">Scenario</th>
                  <th className="num">Delta</th>
                  <th className="num">Δ%</th>
                </tr>
              </thead>
              <tbody>
                {run.rows.slice(0, MAX_ROWS).map((row, index) => (
                  <tr key={index}>
                    {names.map((_name, col) => (
                      <td key={col}>{formatValue(row.group[col])}</td>
                    ))}
                    <td className="num">{formatValue(row.base)}</td>
                    <td className="num">{formatValue(row.scenario)}</td>
                    <td className="num">{formatValue(row.delta)}</td>
                    <td className="num">
                      {row.delta_pct != null ? `${row.delta_pct.toFixed(1)}%` : "—"}
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        </>
      )}

      <NoteList title="Stated assumptions" notes={manifest?.assumptions ?? []} />
      <Warnings warnings={run.warnings.length ? run.warnings : (manifest?.warnings ?? [])} />

      <Evidence
        label="Scenario run"
        id={run.id}
        versions={[{ label: "Dataset version", value: run.dataset_version }]}
        datasetHash={run.dataset_hash}
        planHash={run.plan_hash}
        queries={evidence?.queries ?? run.queries}
        extra={
          manifest ? (
            <div className="kv">
              <dt>Group columns</dt>
              <dd>{manifest.group_names.join(", ") || "all rows"}</dd>
            </div>
          ) : undefined
        }
      />
    </section>
  );
}
