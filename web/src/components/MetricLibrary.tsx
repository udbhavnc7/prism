import { useEffect, useState } from "react";
import { api } from "../api";
import type { DatasetVersion, LibraryMetric, MetricDraft } from "../types";
import MetricEvaluator from "./MetricEvaluator";
import { MetricEvidence } from "./MetricEvidence";
import { messageOf } from "./modes/shared";
import { NeatMeshBanner } from "./ui-kit/NeatMeshBanner";
import { ShineBorder } from "./ui-kit/CraftworkMotion";

interface Props {
  version: DatasetVersion | null;
  onAsk: (name: string) => void;
}

function Editor({ version, existing, onSaved, onCancel }: {
  version: DatasetVersion; existing?: LibraryMetric; onSaved: () => void; onCancel: () => void;
}) {
  const numbers = version.columns.filter(c => c.dtype === "integer" || c.dtype === "float");
  const dates = version.columns.filter(c => c.dtype === "date" || c.dtype === "datetime");
  const [draft, setDraft] = useState<MetricDraft>(() => ({
    name: existing?.name ?? "", unit: existing?.unit ?? "", base_column: existing?.base_column ?? numbers[0]?.id ?? "",
    adjustments: existing?.adjustments ?? [], date_column: existing?.date_column ?? null,
  }));
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const nameOf = (id: string) => version.columns.find(c => c.id === id)?.name ?? id;
  const formula = [nameOf(draft.base_column), ...draft.adjustments.map(t =>
    (t.operation === "add" ? "+ " : "− ") + nameOf(t.column))].join(" ");
  const unused = numbers.filter(c => c.id !== draft.base_column && !draft.adjustments.some(a => a.column === c.id));
  const change = (patch: Partial<MetricDraft>) => setDraft(current => ({...current, ...patch}));
  return <form className="panel metric-editor" onSubmit={async event => {
    event.preventDefault(); setBusy(true); setError("");
    try { await api.saveMetric(draft, version.id, existing); onSaved(); }
    catch (e) { setError(messageOf(e)); }
    finally { setBusy(false); }
  }}>
    <h2>{existing ? "Revise " + existing.name : "Define a metric"}</h2>
    <fieldset disabled={busy}>
      <div className="field-row">
        <label className="field">Metric name<input required maxLength={64} placeholder="Net revenue" value={draft.name}
          disabled={!!existing} onChange={e => change({ name: e.target.value })} /></label>
        <label className="field">Unit<input required maxLength={64} placeholder="e.g. USD" value={draft.unit}
          onChange={e => change({ unit: e.target.value })} /></label>
      </div>
      <div className="field-row">
        <label className="field">Base amount<select required value={draft.base_column} onChange={e => change({ base_column: e.target.value })}>
          {numbers.map(c => <option key={c.id} value={c.id} disabled={draft.adjustments.some(a => a.column === c.id)}>{c.name}</option>)}
        </select></label>
        <label className="field">Reporting date<select value={draft.date_column ?? ""} onChange={e => change({ date_column: e.target.value || null })}>
          <option value="">No default</option>{dates.map(c => <option key={c.id} value={c.id}>{c.name}</option>)}
        </select></label>
      </div>
      {draft.adjustments.map((term, i) => <div className="field-row" key={i}>
        <label className="field">Operation<select value={term.operation} onChange={e => change({
          adjustments: draft.adjustments.map((t,j) => j === i ? {...t, operation: e.target.value as typeof term.operation} : t)
        })}><option value="subtract">Subtract</option><option value="add">Add</option></select></label>
        <label className="field">Adjustment column<select value={term.column} onChange={e => change({
          adjustments: draft.adjustments.map((t,j) => j === i ? {...t, column: e.target.value} : t)
        })}>{numbers.filter(c => c.id === term.column || unused.some(u => c.id === u.id)).map(c => <option key={c.id} value={c.id}>{c.name}</option>)}</select></label>
        <button type="button" className="btn btn--small" onClick={() => change({adjustments: draft.adjustments.filter((_,j) => j !== i)})}>Remove</button>
      </div>)}
      <button type="button" className="btn btn--soft" disabled={!unused.length || draft.adjustments.length >= 12}
        onClick={() => change({ adjustments: [...draft.adjustments, {operation:"subtract", column:unused[0].id}] })}>Add adjustment</button>
      <code className="formula-preview">SUM({formula})</code>
      <p className="muted small">Missing base amounts are excluded. Missing adjustments count as zero. The unit labels the result without converting values.</p>
      {error && <p role="alert" className="error-text">{error}</p>}
      <div className="row-wrap"><button className="btn btn--primary" disabled={!numbers.length}>{busy ? "Saving…" : existing ? "Save new revision" : "Save metric"}</button>
        <button type="button" className="btn" onClick={onCancel}>Cancel</button></div>
    </fieldset>
  </form>;
}

export default function MetricLibrary({ version, onAsk }: Props) {
  const [metrics, setMetrics] = useState<LibraryMetric[]>([]);
  const [editing, setEditing] = useState<string | null>(null);
  const [refresh, setRefresh] = useState(0);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState("");
  useEffect(() => {
    let active = true;
    api.metrics(version?.id).then(r => { if (active) {setMetrics(r.metrics); setError("");} })
      .catch(e => { if (active) setError(messageOf(e)); })
      .finally(() => { if (active) setLoading(false); });
    return () => { active = false; };
  }, [version?.id, refresh]);
  return <>
    <section className="dashboard-intro dashboard-intro--ambient relative overflow-hidden">
      <NeatMeshBanner opacity={0.82} speed={2.0} />
      <ShineBorder borderWidth={1} duration={16} />
      <div className="relative z-10">
        <h1>Shared metrics</h1>
        <p>Define a calculation once and use its name on any workspace dataset with matching columns.</p>
      </div>
      <button className="btn btn--primary relative z-10" disabled={!version || editing !== null} onClick={() => setEditing("new")}>Define metric</button>
    </section>
    {!version && <p className="notice">Select or upload a dataset to choose the formula columns.</p>}
    {error && <p role="alert" className="error-text">{error}</p>}
    {version && editing && <Editor key={editing} version={version} existing={metrics.find(m => m.id === editing)}
      onCancel={() => setEditing(null)} onSaved={() => { setEditing(null); setRefresh(n => n + 1); }} />}
    {loading ? <p>Loading metrics…</p> : !metrics.length && !editing && !error ? <p className="notice">No metrics have been defined in this workspace.</p> : null}
    <div className="metric-library">{metrics.map(m => <article key={m.id} className="panel">
      <h2>{m.name}</h2><code className="formula-preview">{m.formula}</code><MetricEvidence metric={m} />
      {m.issues.map(i => <p className="error-text" key={i.message}>{i.message}</p>)}
      <div className="row-wrap"><button className="btn btn--primary btn--small" disabled={!version || !!m.issues.length}
        onClick={() => onAsk(m.name)}>Ask AI Analyst</button>
        <button className="btn btn--small" disabled={!version || editing !== null} onClick={() => setEditing(m.id)}>Edit definition</button>
      </div>
    </article>)}</div>
    <MetricEvaluator metrics={metrics} version={version} onRefresh={() => setRefresh((n) => n + 1)} />
  </>;
}
