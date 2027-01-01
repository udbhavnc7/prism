import { MetricEvidence } from "./MetricEvidence";
import KpiInvestigation from "./KpiInvestigation";
import { useEffect, useRef, useState } from "react";

import { api } from "../api";
import type { DatasetUpload } from "./CsvUploadDialog";
import type { AnalysisRun, Comparison, DatasetVersion, ReplayPreview, SavedAnalysis, SchemaChange } from "../types";
import { messageOf, pollJob } from "./modes/shared";
import { ShineBorder } from "./ui-kit/CraftworkMotion";
import { NeatMeshBanner } from "./ui-kit/NeatMeshBanner";
import { PatternCraftSurface } from "./ui-kit/PatternCraftSurface";

function SchemaChanges({ changes }: { changes: SchemaChange[] }) {
  if (!changes.length) return <p className="muted small">Column names, types and roles match.</p>;
  return <details className="evidence">
    <summary>Schema changes ({changes.length})</summary>
    <ul>{changes.map(c => <li key={c.column}><code>{c.column}</code> · {c.before ?? "Missing"} → {c.after ?? "Missing"}</li>)}</ul>
  </details>;
}

function ComparisonView({ id }: { id: string }) {
  const [offset, setOffset] = useState(0);
  const [includeAll, setIncludeAll] = useState(false);
  const [diff, setDiff] = useState<Comparison | null>(null);
  const [error, setError] = useState("");
  useEffect(() => {
    let active = true;
    setDiff(null);
    setError("");
    api.comparison(id, offset, includeAll).then(data => {
      if (active) setDiff(data);
    }).catch(e => { if (active) setError(messageOf(e)); });
    return () => { active = false; };
  }, [id, offset, includeAll]);

  if (error) return <p role="alert" className="error-text">{error}</p>;
  if (!diff) return <p role="status">Loading comparison…</p>;
  const { before, after } = diff;
  return <section className="panel replay-diff">
    <h2>Changes from v{before.version} to v{after.version}</h2>
    <p className="muted">Comparing the returned results, including any filters and row limits in the saved plan.</p>
    {(before.truncated || after.truncated) && <p className="notice">At least one result reached its output cap. This comparison covers the stored rows only.</p>}
    {diff.operation === "distribution" && <p className="notice">Histogram bins are recalculated for each version. Compare the bin ranges before interpreting count changes.</p>}
    {diff.metric && <MetricEvidence metric={diff.metric} />}
    <div className="metric-grid">{Object.entries(diff.counts).map(([status, count]) =>
      <div className="metric" key={status}><span className="metric__label">{status}</span><strong className="metric__value">{count}</strong></div>
    )}</div>
    <label><input type="checkbox" checked={includeAll} onChange={e => { setIncludeAll(e.target.checked); setOffset(0); }} /> Include unchanged groups</label>
    {diff.rows.length ? <div className="table-wrap"><table className="grid">
      <thead><tr><th>Group</th><th>Status</th><th>Metric</th><th>Original · v{before.version}</th><th>Replay · v{after.version}</th><th>Difference</th><th>Change %</th></tr></thead>
      <tbody>{diff.rows.map((row, i) => (row.cells.length ? row.cells : [null]).map((cell, j) => <tr key={i + "-" + j}>
        {j === 0 && <><th scope="rowgroup" rowSpan={row.cells.length || 1}>
          {Object.entries(row.key).map(([k, v]) => k + " = " + (v === null ? "(null)" : JSON.stringify(v))).join(" · ") || "Overall"}
          {row.before_position !== null && row.after_position !== null && row.before_position !== row.after_position &&
            <small>Position {row.before_position} → {row.after_position}</small>}
        </th><td rowSpan={row.cells.length || 1}><span className="chip">{row.status}</span></td></>}
        <td>{cell?.column === "sum_" + diff.metric?.id ? diff.metric?.name : cell?.column ?? "Group membership"}{cell?.unit && <small>{cell.unit}</small>}</td>
        <td>{row.status === "added" || !cell ? "—" : cell.before ?? "null"}</td>
        <td>{row.status === "removed" || !cell ? "—" : cell.after ?? "null"}</td>
        <td className={cell?.delta != null && cell.before !== cell.after ? "replay-delta" : undefined}>{cell?.delta ?? "—"}</td>
        <td>{cell?.percent == null ? "—" : cell.percent + "%"}</td>
      </tr>))}</tbody>
    </table></div> : <p className="notice">{diff.counts.unchanged ? "All returned groups match." : "Both results are empty."}</p>}
    {diff.total > 25 && <div className="row-wrap">
      <button className="btn btn--small" disabled={!offset} onClick={() => setOffset(offset - 25)}>Previous</button>
      <span>{offset + 1}–{Math.min(offset + 25, diff.total)} of {diff.total} groups</span>
      <button className="btn btn--small" disabled={offset + 25 >= diff.total} onClick={() => setOffset(offset + 25)}>Next</button>
    </div>}
    <p className="muted small">Percentage change uses the absolute original value as its denominator. A dash indicates a missing comparison or a zero denominator.</p>
    {diff.operation === "aggregate" && <KpiInvestigation replay={id} />}
    <SchemaChanges changes={diff.schema_changes} />
    <details className="evidence"><summary>Evidence for both runs</summary>
      {[before, after].map(ev => <div key={ev.analysis_id} className="replay-evidence">
        <strong>v{ev.version} · {ev.input_rows.toLocaleString()} dataset rows · {ev.result_rows} result rows</strong>
        <code>Dataset {ev.dataset_hash}</code><code>Plan {ev.plan_hash}</code>
        <a href={api.analysisReportUrl(ev.analysis_id, "json")}>Download v{ev.version} evidence</a>
      </div>)}
    </details>
  </section>;
}

function RunOnVersion({ id, target, onDone }: { id: string; target: string; onDone: (id: string) => void }) {
  const [preview, setPreview] = useState<ReplayPreview | null>(null);
  const [error, setError] = useState("");
  const [stage, setStage] = useState("");
  const active = useRef(false);
  const running = useRef(false);
  useEffect(() => {
    active.current = true;
    let current = true;
    api.replayPreview(id, target).then(value => { if (current) setPreview(value); })
      .catch(e => { if (current) setError(messageOf(e)); });
    return () => { active.current = false; current = false; };
  }, [id, target]);

  async function run() {
    if (running.current) return;
    running.current = true;
    setStage("Submitting");
    setError("");
    try {
      const job = await api.replay(id, target);
      await pollJob(job.job_id, state => { if (active.current) setStage(state); }, "replay");
      if (active.current) onDone(job.analysis_id);
    } catch (e) { if (active.current) setError(messageOf(e)); }
    finally { running.current = false; if (active.current) setStage(""); }
  }
  return <div className="replay-check">
    {preview && <><SchemaChanges changes={preview.schema_changes} />
      {preview.issues.map((issue, i) => <p key={i} className={issue.severity === "error" ? "error-text" : "muted small"}>{issue.message}</p>)}</>}
    {error && <p role="alert" className="error-text">{error}</p>}
    <button className="btn btn--primary" disabled={!preview?.valid || !!stage} onClick={() => void run()}>
      {stage ? "Replay · " + stage : "Run & compare"}
    </button>
  </div>;
}

function SavedRun({ id, onSaved, onVersionAdded, uploadDataset }: {
  id: string; onSaved: () => void; onVersionAdded: () => void; uploadDataset: DatasetUpload;
}) {
  const [source, setSource] = useState<AnalysisRun | null>(null);
  const [versions, setVersions] = useState<DatasetVersion[]>([]);
  const [target, setTarget] = useState("");
  const [comparison, setComparison] = useState("");
  const [uploading, setUploading] = useState(false);
  const [error, setError] = useState("");
  const file = useRef<HTMLInputElement>(null);
  useEffect(() => {
    let active = true;
    async function load() {
      const { analysis } = await api.analysis(id);
      const original = await api.version(analysis.dataset_version);
      const list = await api.versions(original.dataset_id);
      if (!active) return;
      setSource(analysis);
      setVersions(list.versions);
      const newer = list.versions.filter(v => v.version > original.version);
      setTarget(newer[newer.length - 1]?.id ?? "");
      if (analysis.replay_of) setComparison(id);
    }
    load().catch(e => { if (active) setError(messageOf(e)); });
    return () => { active = false; };
  }, [id]);

  const original = versions.find(v => v.id === source?.dataset_version);
  async function upload(revision: File) {
    if (!original) return;
    setUploading(true);
    setError("");
    try {
      const next = await uploadDataset(revision, original.dataset_id);
      if (!next) return;
      setVersions(v => [...v, next]);
      setTarget(next.id);
      setComparison("");
      onVersionAdded();
    } catch (e) { setError(messageOf(e)); }
    finally { setUploading(false); }
  }
  return <>
    {error && <p role="alert" className="error-text">{error}</p>}
    {source && original ? <section className="panel replay-setup">
      <h2>{source.source_question || source.chart?.title || "Saved analysis"}</h2>
      <p className="muted">Selected analysis ran on v{original.version} · {original.rows.toLocaleString()} dataset rows.
        The replay keeps the saved filters, date windows, aggregations and sort order.</p>
      <div className="row-wrap">
        <label className="field">Newer snapshot
          <select value={target} disabled={uploading || !target} onChange={e => { setTarget(e.target.value); setComparison(""); }}>
            {!target && <option value="">Upload a revised file to create a version</option>}
            {versions.filter(v => v.version > original.version).map(v =>
              <option key={v.id} value={v.id}>v{v.version} · {v.rows.toLocaleString()} rows · {v.content_hash.slice(0, 10)}</option>)}
          </select>
        </label>
        <input type="file" hidden ref={file} accept=".csv,.tsv,.txt,.xlsx,.xlsm,.parquet,.json" onChange={e => {
          const next = e.target.files?.[0]; e.target.value = ""; if (next) void upload(next);
        }} />
        <button className="btn btn--soft" disabled={uploading} onClick={() => file.current?.click()}>
          {uploading ? "Uploading…" : "Upload new version"}
        </button>
      </div>
      {target && <RunOnVersion key={target} id={id} target={target} onDone={next => { setComparison(next); onSaved(); }} />}
    </section> : !error && <p role="status">Loading saved plan…</p>}
    {comparison && <ComparisonView key={comparison} id={comparison} />}
  </>;
}

export default function ReplayWorkspace({ initialId, onVersionAdded, uploadDataset }: {
  initialId: string | null; onVersionAdded: () => void; uploadDataset: DatasetUpload;
}) {
  const [list, setList] = useState<SavedAnalysis[]>([]);
  const [selected, setSelected] = useState(initialId ?? "");
  const [hasMore, setHasMore] = useState(false);
  const [busy, setBusy] = useState(true);
  const [error, setError] = useState("");
  const [revision, setRevision] = useState(0);
  useEffect(() => {
    let active = true;
    setBusy(true);
    api.savedAnalyses().then(data => {
      if (!active) return;
      setList(data.analyses); setHasMore(data.has_more); setError("");
      setSelected(current => current || data.analyses[0]?.id || "");
    }).catch(e => { if (active) setError(messageOf(e)); })
      .finally(() => { if (active) setBusy(false); });
    return () => { active = false; };
  }, [revision]);
  async function more() {
    setBusy(true);
    try {
      const data = await api.savedAnalyses(list.length);
      setList(current => [...new Map([...current, ...data.analyses].map(run => [run.id, run])).values()]);
      setHasMore(data.has_more);
    } catch (e) { setError(messageOf(e)); }
    finally { setBusy(false); }
  }
  return <>
    <section className="dashboard-intro relative overflow-hidden">
      <NeatMeshBanner opacity={0.14} speed={1.5} />
      <PatternCraftSurface variant="dashed-top-fade" opacity={0.25} />
      <ShineBorder borderWidth={1.5} duration={16} />
      <div className="relative z-10">
        <h1>Replay &amp; compare</h1>
        <p>Run a saved analysis on a newer snapshot and inspect each group side by side.</p>
      </div>
    </section>
    <section className="panel replay-library"><label className="field">Saved analysis
      <select value={selected} onChange={e => setSelected(e.target.value)} disabled={!list.length}>
        {selected && !list.some(s => s.id === selected) && <option value={selected}>Selected analysis · {selected}</option>}
        {!selected && <option value="">{busy ? "Loading saved analyses…" : "No completed analyses yet"}</option>}
        {list.map(s => <option key={s.id} value={s.id}>{s.dataset_name} · v{s.version} · {s.replay_of ? "Replay · " : ""}{s.title} · {new Date(s.created_at).toLocaleString()}</option>)}
      </select></label>
      {hasMore && <button disabled={busy} className="btn btn--small" onClick={() => void more()}>Load older analyses</button>}
      {!selected && !busy && !error && <p>Run an analysis in AI Analyst to save its plan and result here.</p>}
      {error && <p role="alert" className="error-text">{error}</p>}
    </section>
    {selected && <SavedRun key={selected} id={selected} onSaved={() => setRevision(v => v + 1)} onVersionAdded={onVersionAdded} uploadDataset={uploadDataset} />}
  </>;
}
