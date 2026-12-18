import { useEffect, useState } from "react";
import type { EChartsOption } from "echarts";

import { api } from "../api";
import { formatValue } from "../format";
import EChartBox from "./EChartBox";
import { BorderBeam } from "./ui-kit/CraftworkMotion";
import { AttractButton } from "./ui-kit/KokonutUI";
import { PatternCraftSurface } from "./ui-kit/PatternCraftSurface";
import type {
  AnomalyBundle,
  AnomalyPlan,
  AnomalyProposal,
  DatasetVersion,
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

const METHODS = [
  { value: "iqr", label: "IQR (Tukey fences)" },
  { value: "mad", label: "MAD (robust z-score)" },
  { value: "zscore", label: "Z-score (mean / stdev)" },
];
const NUMERIC = new Set(["integer", "float"]);
const MAX_ROWS = 60;

interface Props {
  version: DatasetVersion | null;
}

export default function Anomalies({ version }: Props) {
  const [column, setColumn] = useState("");
  const [method, setMethod] = useState("");
  const [threshold, setThreshold] = useState("");
  const [groupBy, setGroupBy] = useState("");
  const [limit, setLimit] = useState("");
  const [proposal, setProposal] = useState<AnomalyProposal | null>(null);
  const [bundle, setBundle] = useState<AnomalyBundle | null>(null);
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
    void api
      .anomalies()
      .then((data) => setHistory(data.runs))
      .catch(() => setHistory([]));
  }, [version?.id]);

  async function refreshHistory() {
    try {
      setHistory((await api.anomalies()).runs);
    } catch {
      // History is optional; the result itself is authoritative.
    }
  }

  async function handlePreview() {
    if (!version) return;
    setError(null);
    setBusy(true);
    setBundle(null);
    setJobState(null);
    try {
      setProposal(
        await api.previewAnomaly({
          dataset_version: version.id,
          column: column || null,
          method: method || null,
          threshold: threshold ? Number(threshold) : null,
          group_by: groupBy ? [groupBy] : null,
          limit: limit ? Number(limit) : null,
        }),
      );
    } catch (caught) {
      setError(messageOf(caught));
    } finally {
      setBusy(false);
    }
  }

  async function handleRun(plan: AnomalyPlan) {
    if (!version) return;
    setError(null);
    setBusy(true);
    setBundle(null);
    setJobState("QUEUED");
    try {
      const submission = await api.submitAnomaly({
        dataset_version: version.id,
        plan,
      });
      if (submission.outcome !== "job" || !submission.job_id || !submission.anomaly_run_id) {
        throw new Error(submission.reason ?? submission.question ?? "The scan was refused.");
      }
      setActiveJobId(submission.job_id);
      await pollJob(submission.job_id, setJobState, "anomaly scan");
      setBundle(await api.anomaly(submission.anomaly_run_id));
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
      setBundle(await api.anomaly(runId));
    } catch (caught) {
      setError(messageOf(caught));
    } finally {
      setBusy(false);
    }
  }

  const measures =
    version?.columns.filter((c) => NUMERIC.has(c.dtype) && c.role !== "identifier") ?? [];
  const groups = version?.columns.filter((c) => c.role === "dimension") ?? [];

  const nameOf = (id: string | null) =>
    id ? version?.columns.find((c) => c.id === id)?.name ?? id : "—";

  return (
    <>
      <section className="panel ask">
        <h2>Anomaly scan</h2>
        <p className="muted small">
          PRISM scores one numeric column against a robust centre computed from this dataset
          version. Flagged rows are unusual relative to the data; they are not claims of error
          or cause. Nothing runs until you confirm the proposed plan.
        </p>
        <div className="field-row">
          <label className="field">
            <span>Numeric column</span>
            <select value={column} onChange={(e) => setColumn(e.target.value)} disabled={!version || busy}>
              <option value="">Auto</option>
              {measures.map((c) => (
                <option key={c.id} value={c.id}>
                  {c.name}
                </option>
              ))}
            </select>
          </label>
          <label className="field">
            <span>Method</span>
            <select value={method} onChange={(e) => setMethod(e.target.value)} disabled={!version || busy}>
              <option value="">Auto (robust)</option>
              {METHODS.map((m) => (
                <option key={m.value} value={m.value}>
                  {m.label}
                </option>
              ))}
            </select>
          </label>
          <label className="field">
            <span>Group by</span>
            <select value={groupBy} onChange={(e) => setGroupBy(e.target.value)} disabled={!version || busy}>
              <option value="">No grouping</option>
              {groups.map((c) => (
                <option key={c.id} value={c.id}>
                  {c.name}
                </option>
              ))}
            </select>
          </label>
        </div>
        <div className="field-row">
          <label className="field">
            <span>Threshold (method units)</span>
            <input
              className="text-input"
              type="number"
              step="0.1"
              value={threshold}
              placeholder="auto"
              onChange={(e) => setThreshold(e.target.value)}
              disabled={!version || busy}
            />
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
        <div className="ask__actions">
          <button className="btn btn--soft" onClick={() => void handlePreview()} disabled={!version || busy}>
            Preview scan plan
          </button>
          {jobState && <span className={stateChipClass(jobState)}>{jobState}</span>}
          {activeJobId && jobState && !["SUCCEEDED", "FAILED", "CANCELLED"].includes(jobState) && (
            <button
              className="btn btn--danger btn--small"
              onClick={() => void api.cancelJob(activeJobId).catch(() => {})}
            >
              Cancel
            </button>
          )}
        </div>
      </section>

      {proposal && proposal.outcome !== "plan" && (
        <Refusal
          outcome={proposal.outcome}
          reason={proposal.reason}
          question={proposal.question}
          noun="anomaly scan"
        />
      )}

      {proposal?.plan && (
        <section className="panel">
          <div className="result__head">
            <h3>Proposed scan</h3>
            <span className="muted">— nothing has been executed yet</span>
          </div>
          <dl className="kv-list">
            <div className="kv">
              <dt>Column</dt>
              <dd>{nameOf(proposal.plan.column)}</dd>
            </div>
            <div className="kv">
              <dt>Method</dt>
              <dd className="mono">{proposal.plan.method}</dd>
            </div>
            <div className="kv">
              <dt>Threshold</dt>
              <dd>{formatValue(proposal.plan.threshold)}</dd>
            </div>
            <div className="kv">
              <dt>Grouped by</dt>
              <dd>{nameOf(proposal.plan.group_by[0] ?? null)}</dd>
            </div>
            <div className="kv">
              <dt>Report cap</dt>
              <dd>{formatValue(proposal.plan.limit)}</dd>
            </div>
          </dl>
          <ProposalNotes {...proposal} />
          <div className="ask__actions">
            <AttractButton
              type="button"
              className="btn btn--primary"
              onClick={() => void handleRun(proposal.plan as AnomalyPlan)}
              disabled={busy}
            >
              {busy ? "Scanning…" : "Run this scan"}
            </AttractButton>
          </div>
        </section>
      )}

      {error && (
        <section className="panel error">
          <strong>Error:</strong> {error}
        </section>
      )}

      {bundle?.run && <AnomalyReport bundle={bundle} version={version} />}
      <RunHistory runs={history} onOpen={(id) => void handleOpen(id)} label="anomaly" />
    </>
  );
}

function AnomalyReport({ bundle, version }: { bundle: AnomalyBundle; version: DatasetVersion | null }) {
  const { run, evidence } = bundle;
  const manifest = run.manifest;
  const nameOf = (id: string | null) =>
    id ? version?.columns.find((c) => c.id === id)?.name ?? id : id ?? "all rows";

  return (
    <section className="panel result relative overflow-hidden">
      <PatternCraftSurface variant="dashed-top-fade" opacity={0.18} />
      <BorderBeam size={110} duration={9} />
      <div className="result__head relative z-10">
        <h2>Anomaly scan</h2>
        {manifest && <span className="chip chip--accent">{manifest.method}</span>}
        {manifest && <span className="chip">{nameOf(manifest.column)}</span>}
        {manifest?.group_column && <span className="chip">by {nameOf(manifest.group_column)}</span>}
      </div>

      {run.explanation && <p className="explanation">{run.explanation}</p>}

      {manifest && (
        <div className="metric-grid">
          <Metric label="Rows scanned" value={formatValue(manifest.rows_scanned)} />
          <Metric label="Groups analyzed" value={formatValue(manifest.groups_analyzed)} />
          <Metric label="Anomalies found" value={formatValue(manifest.anomalies_found)} tone="warn" />
          <Metric label="Anomalies reported" value={formatValue(manifest.anomalies_reported)} sub="bounded output" />
        </div>
      )}

      {run.anomalies.length > 0 && (
        <EChartBox
          height={280}
          className="chart chart--compact"
          buildOption={(colors): EChartsOption => {
            const pts = run.anomalies.slice(0, MAX_ROWS);
            return {
              title: {
                text: "Flagged outliers (robust score vs observed value)",
                textStyle: { color: colors.ink, fontSize: 13, fontWeight: 600 },
                left: 8,
                top: 4,
              },
              tooltip: {
                trigger: "item",
                backgroundColor: colors.panelRaised,
                borderColor: colors.line,
                textStyle: { color: colors.ink, fontSize: 12 },
              },
              grid: { left: 64, right: 24, top: 40, bottom: 40 },
              xAxis: {
                type: "value",
                name: "Robust score",
                nameLocation: "middle",
                nameGap: 24,
                nameTextStyle: { color: colors.muted, fontSize: 11 },
                axisLabel: { color: colors.muted, fontSize: 11 },
                splitLine: { lineStyle: { color: colors.line } },
              },
              yAxis: {
                type: "value",
                name: nameOf(manifest?.column ?? null),
                nameTextStyle: { color: colors.muted, fontSize: 11 },
                axisLabel: { color: colors.muted, fontSize: 11 },
                splitLine: { lineStyle: { color: colors.line } },
              },
              series: [
                {
                  type: "scatter",
                  symbolSize: 10,
                  data: pts.map((p) => ({
                    value: [p.score, p.value],
                    name: p.group ?? "all rows",
                    itemStyle: {
                      color: p.direction === "high" ? colors.warn : colors.accent,
                      opacity: 0.88,
                    },
                  })),
                },
              ],
            };
          }}
        />
      )}

      <h3 className="spacer-top">Robust bounds per group</h3>
      {run.groups.length === 0 ? (
        <p className="muted">No group had enough observations to compute bounds.</p>
      ) : (
        <div className="table-wrap">
          <table className="grid">
            <thead>
              <tr>
                <th>Group</th>
                <th className="num">Rows</th>
                <th className="num">Centre</th>
                <th className="num">Spread</th>
                <th className="num">Lower</th>
                <th className="num">Upper</th>
                <th className="num">Flagged</th>
              </tr>
            </thead>
            <tbody>
              {run.groups.map((group, index) => (
                <tr key={index}>
                  <td>{group.group ?? "all rows"}</td>
                  <td className="num">{formatValue(group.count)}</td>
                  <td className="num">{formatValue(group.center)}</td>
                  <td className="num">{formatValue(group.spread)}</td>
                  <td className="num">{formatValue(group.lower)}</td>
                  <td className="num">{formatValue(group.upper)}</td>
                  <td className="num">{formatValue(group.flagged)}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}

      <h3 className="spacer-top">Flagged rows</h3>
      {run.anomalies.length === 0 ? (
        <p className="muted">No row crossed the robust threshold.</p>
      ) : (
        <>
          <p className="muted small">
            Showing {Math.min(run.anomalies.length, MAX_ROWS)} of {run.anomalies.length} reported rows.
          </p>
          <div className="table-wrap">
            <table className="grid">
              <thead>
                <tr>
                  <th>Group</th>
                  <th className="num">Value</th>
                  <th className="num">Robust score</th>
                  <th>Direction</th>
                </tr>
              </thead>
              <tbody>
                {run.anomalies.slice(0, MAX_ROWS).map((point, index) => (
                  <tr key={index}>
                    <td>{point.group ?? "all rows"}</td>
                    <td className="num">{formatValue(point.value)}</td>
                    <td className="num">{formatValue(point.score)}</td>
                    <td>
                      <span className={`chip ${point.direction === "high" ? "chip--warn" : "chip"}`}>
                        {point.direction}
                      </span>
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
        label="Anomaly run"
        id={run.id}
        versions={[{ label: "Dataset version", value: run.dataset_version }]}
        datasetHash={run.dataset_hash}
        planHash={run.plan_hash}
        queries={evidence?.queries ?? run.queries}
        extra={
          evidence?.manifest ? (
            <div className="kv">
              <dt>Scan window</dt>
              <dd>
                {formatValue(evidence.manifest.rows_scanned)} rows · {formatValue(evidence.manifest.groups_analyzed)} groups
              </dd>
            </div>
          ) : undefined
        }
      />
    </section>
  );
}
