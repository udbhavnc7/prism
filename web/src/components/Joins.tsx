import { useEffect, useMemo, useState } from "react";

import { api } from "../api";
import { formatValue } from "../format";
import { BorderBeam } from "./ui-kit/CraftworkMotion";
import { AttractButton } from "./ui-kit/KokonutUI";
import { PatternCraftSurface } from "./ui-kit/PatternCraftSurface";
import type {
  DatasetSummary,
  DatasetVersion,
  JoinAgg,
  JoinBundle,
  JoinHow,
  JoinPlan,
  JoinProposal,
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

const AGGS: JoinAgg[] = ["sum", "mean", "median", "min", "max", "count"];
const HOWS: JoinHow[] = ["inner", "left"];
const NUMERIC = new Set(["integer", "float"]);
const MAX_ROWS = 40;

interface Props {
  version: DatasetVersion | null;
  datasets: DatasetSummary[];
}

interface VersionOption {
  id: string;
  label: string;
  version: DatasetVersion;
}

export default function Joins({ version, datasets }: Props) {
  const [catalog, setCatalog] = useState<DatasetVersion[]>([]);
  const [leftId, setLeftId] = useState("");
  const [rightId, setRightId] = useState("");
  const [leftKey, setLeftKey] = useState("");
  const [rightKey, setRightKey] = useState("");
  const [how, setHow] = useState<JoinHow>("inner");
  const [groups, setGroups] = useState<string[]>([]);
  const [measure, setMeasure] = useState("");
  const [aggregation, setAggregation] = useState<JoinAgg | "">("");
  const [previewLimit, setPreviewLimit] = useState("");
  const [proposal, setProposal] = useState<JoinProposal | null>(null);
  const [bundle, setBundle] = useState<JoinBundle | null>(null);
  const [history, setHistory] = useState<{ id: string; created_at: string }[]>([]);
  const [busy, setBusy] = useState(false);
  const [jobState, setJobState] = useState<string | null>(null);
  const [activeJobId, setActiveJobId] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);

  const options = useMemo<VersionOption[]>(() => {
    const list = catalog.slice();
    if (version && !list.some((v) => v.id === version.id)) list.unshift(version);
    return list.map((v) => {
      const name = datasets.find((d) => d.dataset_id === v.dataset_id)?.name ?? v.dataset_id;
      return { id: v.id, label: `${name} · v${v.version}`, version: v };
    });
  }, [catalog, datasets, version]);

  useEffect(() => {
    let active = true;
    Promise.all(datasets.map((d) => api.versions(d.dataset_id).catch(() => ({ versions: [] as DatasetVersion[] }))))
      .then((lists) => {
        if (!active) return;
        setCatalog(lists.flatMap((list) => list.versions));
      });
    return () => {
      active = false;
    };
  }, [datasets]);

  useEffect(() => {
    setProposal(null);
    setBundle(null);
    setJobState(null);
    setError(null);
    setLeftId(version?.id ?? "");
    void api
      .joins()
      .then((data) => setHistory(data.runs))
      .catch(() => setHistory([]));
  }, [version?.id]);

  useEffect(() => {
    if (!leftId) {
      setRightId("");
      return;
    }
    const other = options.find((option) => option.id !== leftId);
    setRightId((current) => (current && current !== leftId ? current : other?.id ?? ""));
  }, [leftId, options]);

  const left = options.find((option) => option.id === leftId)?.version ?? null;
  const right = options.find((option) => option.id === rightId)?.version ?? null;

  useEffect(() => {
    setLeftKey(left?.columns.find((c) => c.role === "identifier")?.id ?? left?.columns[0]?.id ?? "");
    setRightKey(right?.columns.find((c) => c.role === "identifier")?.id ?? right?.columns[0]?.id ?? "");
    setGroups([]);
    setMeasure("");
    setProposal(null);
  }, [left?.id, right?.id]);

  async function refreshHistory() {
    try {
      setHistory((await api.joins()).runs);
    } catch {
      // History is optional.
    }
  }

  function toggleGroup(ref: string) {
    setGroups((current) =>
      current.includes(ref) ? current.filter((item) => item !== ref) : [...current, ref],
    );
  }

  async function handlePreview() {
    if (!left || !right) return;
    setError(null);
    setBusy(true);
    setBundle(null);
    setJobState(null);
    try {
      setProposal(
        await api.previewJoin({
          left_version: left.id,
          right_version: right.id,
          left_key: leftKey || null,
          right_key: rightKey || null,
          how,
          group_by: groups.length ? groups : null,
          measure: measure || null,
          aggregation: aggregation || null,
          preview_limit: previewLimit ? Number(previewLimit) : null,
        }),
      );
    } catch (caught) {
      setError(messageOf(caught));
    } finally {
      setBusy(false);
    }
  }

  async function handleRun(plan: JoinPlan) {
    setError(null);
    setBusy(true);
    setBundle(null);
    setJobState("QUEUED");
    try {
      const submission = await api.submitJoin({
        left_version: plan.left_version,
        right_version: plan.right_version,
        plan,
      });
      if (submission.outcome !== "job" || !submission.job_id || !submission.join_run_id) {
        throw new Error(submission.reason ?? submission.question ?? "The join was refused.");
      }
      setActiveJobId(submission.job_id);
      await pollJob(submission.job_id, setJobState, "join");
      setBundle(await api.join(submission.join_run_id));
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
      setBundle(await api.join(runId));
    } catch (caught) {
      setError(messageOf(caught));
    } finally {
      setBusy(false);
    }
  }

  const groupOptions: { ref: string; label: string }[] = [
    ...(left?.columns ?? [])
      .filter((c) => c.role !== "identifier")
      .map((c) => ({ ref: `left:${c.id}`, label: `L · ${c.name}` })),
    ...(right?.columns ?? [])
      .filter((c) => c.role !== "identifier")
      .map((c) => ({ ref: `right:${c.id}`, label: `R · ${c.name}` })),
  ];
  const measureOptions: { ref: string; label: string }[] = [
    ...(left?.columns ?? [])
      .filter((c) => NUMERIC.has(c.dtype))
      .map((c) => ({ ref: `left:${c.id}`, label: `L · ${c.name}` })),
    ...(right?.columns ?? [])
      .filter((c) => NUMERIC.has(c.dtype))
      .map((c) => ({ ref: `right:${c.id}`, label: `R · ${c.name}` })),
  ];
  const refLabel = (ref: string) =>
    groupOptions.find((option) => option.ref === ref)?.label ??
    measureOptions.find((option) => option.ref === ref)?.label ??
    ref;

  return (
    <>
      <section className="panel ask">
        <h2>Join two dataset versions</h2>
        <p className="muted small">
          A join relates two recorded versions over one typed key pair. Column references are
          side-qualified so no raw SQL is involved, and every displayed row comes from a bounded
          execution. A join is not a causal claim.
        </p>
        {options.length < 2 ? (
          <p className="muted small">Upload a second dataset (or a second version) to join.</p>
        ) : (
          <>
            <div className="field-row">
              <label className="field">
                <span>Left version</span>
                <select value={leftId} onChange={(e) => setLeftId(e.target.value)} disabled={busy}>
                  {options.map((option) => (
                    <option key={option.id} value={option.id}>
                      {option.label}
                    </option>
                  ))}
                </select>
              </label>
              <label className="field">
                <span>Right version</span>
                <select value={rightId} onChange={(e) => setRightId(e.target.value)} disabled={busy}>
                  {options.map((option) => (
                    <option key={option.id} value={option.id}>
                      {option.label}
                    </option>
                  ))}
                </select>
              </label>
              <label className="field">
                <span>Join type</span>
                <select value={how} onChange={(e) => setHow(e.target.value as JoinHow)} disabled={busy}>
                  {HOWS.map((value) => (
                    <option key={value} value={value}>
                      {value}
                    </option>
                  ))}
                </select>
              </label>
            </div>
            <div className="field-row">
              <label className="field">
                <span>Left key</span>
                <select value={leftKey} onChange={(e) => setLeftKey(e.target.value)} disabled={!left || busy}>
                  {(left?.columns ?? []).map((c) => (
                    <option key={c.id} value={c.id}>
                      {c.name} ({c.dtype})
                    </option>
                  ))}
                </select>
              </label>
              <label className="field">
                <span>Right key</span>
                <select value={rightKey} onChange={(e) => setRightKey(e.target.value)} disabled={!right || busy}>
                  {(right?.columns ?? []).map((c) => (
                    <option key={c.id} value={c.id}>
                      {c.name} ({c.dtype})
                    </option>
                  ))}
                </select>
              </label>
            </div>
            <label className="ask__label">Group by (optional — turns the join into an aggregation)</label>
            <div className="chips">
              {groupOptions.map((option) => (
                <button
                  key={option.ref}
                  type="button"
                  className={groups.includes(option.ref) ? "chip chip--accent" : "chip"}
                  onClick={() => toggleGroup(option.ref)}
                  disabled={busy}
                >
                  {option.label}
                </button>
              ))}
            </div>
            <div className="field-row">
              <label className="field">
                <span>Measure</span>
                <select value={measure} onChange={(e) => setMeasure(e.target.value)} disabled={!measureOptions.length || busy}>
                  <option value="">None — bounded preview</option>
                  {measureOptions.map((option) => (
                    <option key={option.ref} value={option.ref}>
                      {option.label}
                    </option>
                  ))}
                </select>
              </label>
              <label className="field">
                <span>Aggregation</span>
                <select
                  value={aggregation}
                  onChange={(e) => setAggregation(e.target.value as JoinAgg | "")}
                  disabled={!measure || busy}
                >
                  <option value="">Auto</option>
                  {AGGS.map((value) => (
                    <option key={value} value={value}>
                      {value}
                    </option>
                  ))}
                </select>
              </label>
              <label className="field">
                <span>Preview at most</span>
                <input
                  className="text-input"
                  type="number"
                  min="1"
                  value={previewLimit}
                  placeholder="bounded default"
                  onChange={(e) => setPreviewLimit(e.target.value)}
                  disabled={busy}
                />
              </label>
            </div>
            <div className="ask__actions">
              <button className="btn btn--soft" onClick={() => void handlePreview()} disabled={!left || !right || busy}>
                Preview join plan
              </button>
              {jobState && <span className={stateChipClass(jobState)}>{jobState}</span>}
              {activeJobId && jobState && !["SUCCEEDED", "FAILED", "CANCELLED"].includes(jobState) && (
                <button className="btn btn--danger btn--small" onClick={() => void api.cancelJob(activeJobId).catch(() => {})}>Cancel</button>
              )}
            </div>
          </>
        )}
      </section>

      {proposal && proposal.outcome !== "plan" && (
        <Refusal
          outcome={proposal.outcome}
          reason={proposal.reason}
          question={proposal.question}
          noun="join"
        />
      )}

      {proposal?.plan && (
        <section className="panel">
          <div className="result__head">
            <h3>Proposed join</h3>
            <span className="muted">— nothing has been executed yet</span>
          </div>
          <dl className="kv-list">
            <div className="kv">
              <dt>Left / right</dt>
              <dd className="mono small break">
                {options.find((o) => o.id === proposal.plan?.left_version)?.label ?? proposal.plan.left_version}
                {" → "}
                {options.find((o) => o.id === proposal.plan?.right_version)?.label ?? proposal.plan.right_version}
              </dd>
            </div>
            <div className="kv">
              <dt>Keys</dt>
              <dd className="mono small">
                {proposal.plan.left_key} = {proposal.plan.right_key} ({proposal.plan.how})
              </dd>
            </div>
            <div className="kv">
              <dt>Grouped by</dt>
              <dd>{proposal.plan.group_by.map(refLabel).join(", ") || "no grouping"}</dd>
            </div>
            <div className="kv">
              <dt>Measure</dt>
              <dd>
                {proposal.plan.measure ? `${refLabel(proposal.plan.measure)} · ${proposal.plan.aggregation}` : "bounded preview"}
              </dd>
            </div>
          </dl>
          <ProposalNotes {...proposal} />
          <div className="ask__actions">
            <AttractButton
              type="button"
              className="btn btn--primary"
              onClick={() => void handleRun(proposal.plan as JoinPlan)}
              disabled={busy}
            >
              {busy ? "Joining…" : "Run this join"}
            </AttractButton>
          </div>
        </section>
      )}

      {error && (
        <section className="panel error">
          <strong>Error:</strong> {error}
        </section>
      )}

      {bundle?.run && <JoinReport bundle={bundle} options={options} />}
      <RunHistory runs={history} onOpen={(id) => void handleOpen(id)} label="join" />
    </>
  );
}

function JoinReport({ bundle, options }: { bundle: JoinBundle; options: VersionOption[] }) {
  const { run, evidence } = bundle;
  const manifest = run.manifest;
  const labelOf = (id: string) => options.find((option) => option.id === id)?.label ?? id;

  return (
    <section className="panel result relative overflow-hidden">
      <PatternCraftSurface variant="dashed-top-fade" opacity={0.18} />
      <BorderBeam size={110} duration={9} />
      <div className="result__head relative z-10">
        <h2>Joined dataset</h2>
        <span className="chip chip--accent">{run.mode}</span>
        {manifest && <span className="chip">{manifest.cardinality}</span>}
      </div>

      {run.explanation && <p className="explanation">{run.explanation}</p>}

      {manifest && (
        <div className="metric-grid">
          <Metric label="Left rows" value={formatValue(manifest.left_rows)} />
          <Metric label="Right rows" value={formatValue(manifest.right_rows)} />
          <Metric label="Joined rows" value={formatValue(manifest.joined_rows)} sub={manifest.how} />
          <Metric label="Columns" value={formatValue(manifest.column_count)} />
        </div>
      )}

      <h3 className="spacer-top">Result rows</h3>
      {run.rows.length === 0 ? (
        <p className="muted">The join produced no rows.</p>
      ) : (
        <>
          <p className="muted small">
            Showing {Math.min(run.rows.length, MAX_ROWS)} of {formatValue(run.row_count)} rows.
          </p>
          <div className="table-wrap">
            <table className="grid">
              <thead>
                <tr>
                  {run.columns.map((column, index) => (
                    <th key={index}>{column}</th>
                  ))}
                </tr>
              </thead>
              <tbody>
                {run.rows.slice(0, MAX_ROWS).map((row, rowIndex) => (
                  <tr key={rowIndex}>
                    {row.map((cell, cellIndex) => (
                      <td key={cellIndex}>{formatValue(cell)}</td>
                    ))}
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
        label="Join run"
        id={run.id}
        versions={[
          { label: "Left version", value: labelOf(run.left_version) },
          { label: "Right version", value: labelOf(run.right_version) },
        ]}
        datasetHash={run.dataset_hash}
        planHash={run.plan_hash}
        queries={evidence?.queries ?? run.queries}
        extra={
          manifest ? (
            <div className="kv">
              <dt>Key cardinality</dt>
              <dd>
                {manifest.cardinality} · {formatValue(manifest.left_key_distinct)} left /{" "}
                {formatValue(manifest.right_key_distinct)} right distinct keys
              </dd>
            </div>
          ) : undefined
        }
      />
    </section>
  );
}
