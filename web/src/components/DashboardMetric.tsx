import { useEffect, useState } from "react";
import { api } from "../api";
import type { AnalysisPlan, DashboardBundle, DatasetVersion, LibraryMetric } from "../types";
import { messageOf, pollJob } from "./modes/shared";

export default function DashboardMetric({version, board, onPinned}: {
  version: DatasetVersion | null; board: string; onPinned: (bundle: DashboardBundle) => void;
}) {
  const [open, setOpen] = useState(false);
  const [metrics, setMetrics] = useState<LibraryMetric[]>([]);
  const [id, setId] = useState("");
  const [group, setGroup] = useState("");
  const [loading, setLoading] = useState(false);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  useEffect(() => {
    if (!open || !version) return;
    let active = true;
    setLoading(true); setError("");
    api.metrics(version.id).then(res => {
      if (!active) return;
      const compatible = res.metrics.filter(m => !m.issues.length);
      setMetrics(compatible); setId(compatible[0]?.id ?? "");
    }).catch(e => { if (active) setError(messageOf(e)); }).finally(() => { if (active) setLoading(false); });
    return () => { active = false; };
  }, [open, version]);
  async function add() {
    const metric = metrics.find(m => m.id === id);
    if (!version || !metric) return;
    setBusy(true); setError("");
    const plan: AnalysisPlan = {
      dataset_version: version.id, operation: "aggregate", group_by: group ? [group] : [],
      filters: [], aggregations: [{column: metric.id, func: "sum", alias: null}], metric, sort: [], target_columns: [],
      time_grain: null, limit: null, histogram_bins: null, comparison_period: null, chart_hint: "auto",
      description: group ? metric.name + " by " + version.columns.find(c => c.id === group)?.name : metric.name,
    };
    try {
      const job = await api.submit({dataset_version: version.id, plan});
      if (!job.job_id || !job.analysis_id) throw new Error(job.reason ?? "The metric could not be executed.");
      await pollJob(job.job_id, () => {}, "shared metric analysis");
      const updated = await api.addDashboardItem(board, {analysis_id:job.analysis_id, title:plan.description});
      onPinned(updated); setOpen(false);
    } catch (e) { setError(messageOf(e)); }
    finally { setBusy(false); }
  }
  if (!open) return <button className="btn btn--soft btn--small" onClick={() => setOpen(true)}>Add metric chart</button>;
  return <div className="notice metric-editor">
    {!version ? <p>Select a dataset to add a metric chart.</p> : loading ? <p>Loading metrics…</p> :
      !metrics.length ? <p>Define a compatible calculation in Shared metrics to use it here.</p> : <div className="field-row">
        <label className="field">Shared metric<select value={id} disabled={busy} onChange={e => setId(e.target.value)}>
          {metrics.map(m => <option key={m.id} value={m.id}>{m.name} · rev {m.revision}</option>)}</select></label>
        <label className="field">Breakdown<select value={group} disabled={busy} onChange={e => setGroup(e.target.value)}>
          <option value="">Overall total</option>
          {version.columns.filter(c => c.role === "dimension").map(c => <option key={c.id} value={c.id}>{c.name}</option>)}</select></label>
      </div>}
    {error && <p role="alert" className="error-text">{error}</p>}
    <div className="row-wrap">
      <button className="btn btn--primary btn--small" disabled={!id || busy || loading} onClick={() => void add()}>{busy ? "Computing…" : "Compute & pin"}</button>
      <button className="btn btn--small" disabled={busy} onClick={() => setOpen(false)}>Cancel</button>
    </div>
  </div>;
}
