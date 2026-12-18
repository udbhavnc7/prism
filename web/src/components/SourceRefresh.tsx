import { useEffect, useState } from "react";
import { api } from "../api";
import type { DatasetSummary, RefreshPolicy, RefreshStatus, SemanticColumn } from "../types";
import { messageOf } from "./modes/shared";
import { ShineBorder } from "./ui-kit/CraftworkMotion";
import { NeatMeshBanner } from "./ui-kit/NeatMeshBanner";

function Settings({ dataset, onChanged }: { dataset: string; onChanged: () => void }) {
  const [state, setState] = useState<RefreshStatus | null>(null);
  const [columns, setColumns] = useState<SemanticColumn[]>([]);
  const [draft, setDraft] = useState<RefreshPolicy | null>(null);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const [notice, setNotice] = useState("");
  useEffect(() => {
    let active = true;
    async function load() {
      const status = await api.refreshStatus(dataset);
      const version = await api.version(status.latest);
      if (!active) return;
      setState(status);
      setColumns(version.columns);
      setDraft(old => old ?? status.policy ?? {
        source: status.sources[0] ?? "", interval_minutes: 0, unique_key: null,
        required: [], date_column: null, max_age_hours: 24
      });
    }
    const reload = () => load().catch(e => { if (active) setError(messageOf(e)); });
    void reload();
    const timer = window.setInterval(reload, 15000);
    return () => { active = false; window.clearInterval(timer); };
  }, [dataset]);
  async function submit(run: boolean) {
    if (!draft) return;
    setBusy(true);
    setError("");
    setNotice("");
    try {
      if (run) {
        const result = await api.runRefresh(dataset);
        setState(await api.refreshStatus(dataset));
        if (result.status === "accepted") onChanged();
        setNotice("Refresh " + result.status + ".");
      } else {
        setState(await api.saveRefresh(dataset, draft));
        setNotice("Source and quality rules saved.");
      }
    } catch (e) { setError(messageOf(e)); }
    finally { setBusy(false); }
  }
  const update = (patch: Partial<RefreshPolicy>) => setDraft(old => old && { ...old, ...patch });
  return <>
    {error && <p role="alert" className="error-text">{error}</p>}
    {state && draft && <>
      <form className="panel" onSubmit={e => { e.preventDefault(); void submit(false); }}>
        <h2>Source and quality rules</h2>
        <fieldset className="field-stack" disabled={busy || state.busy}>
          <label className="field">Read-only source<select value={draft.source} onChange={e => update({ source: e.target.value })}>
            {state.sources.map(s => <option key={s}>{s}</option>)}</select></label>
          <label className="field">Refresh every (minutes, 0 for manual)<input type="number" min={0} max={43200} required
            value={draft.interval_minutes} onChange={e => update({ interval_minutes: Number(e.target.value) })} /></label>
          <label className="field">Unique key<select value={draft.unique_key ?? ""} onChange={e => update({ unique_key: e.target.value || null })}>
            <option value="">None</option>{columns.map(c => <option key={c.id}>{c.name}</option>)}</select></label>
          <details><summary>Required columns ({draft.required.length})</summary>
            {columns.map(c => <label className="field" key={c.id}><span><input type="checkbox" checked={draft.required.includes(c.name)}
              onChange={e => update({ required: e.target.checked ? [...draft.required, c.name] : draft.required.filter(n => n !== c.name) })} /> {c.name}</span></label>)}
          </details>
          <label className="field">Freshness column<select value={draft.date_column ?? ""} onChange={e => update({ date_column: e.target.value || null })}>
            <option value="">None</option>{columns.filter(c => ["date","datetime"].includes(c.dtype)).map(c => <option key={c.id}>{c.name}</option>)}</select></label>
          {draft.date_column && <label className="field">Maximum age in hours<input type="number" min={1} max={87600} required value={draft.max_age_hours}
            onChange={e => update({ max_age_hours: Number(e.target.value) })} /></label>}
          <div className="row-wrap"><button className="btn btn--primary" disabled={!draft.source}>Save rules</button>
            <button type="button" className="btn" disabled={!state.policy || JSON.stringify(draft) !== JSON.stringify(state.policy)}
              onClick={() => void submit(true)}>Refresh now</button></div>
        </fieldset>
      </form>
      <section className="panel"><h2>Refresh history</h2>
        <p className="muted">Current snapshot {state.latest.split(":").pop()} · {state.busy ? "Refresh in progress" :
          state.due ? "Next refresh " + new Date(state.due * 1000).toLocaleString() : "Manual refresh"}</p>
        {notice && <p role="status">{notice}</p>}
        {state.runs.length ? <div className="table-wrap"><table className="grid"><thead><tr>
          <th>Started</th><th>Source</th><th>Outcome</th><th>Snapshot</th><th>Quality findings</th>
        </tr></thead><tbody>{state.runs.map(r => <tr key={r.started}><td>{new Date(r.started * 1000).toLocaleString()}<small>{r.trigger}</small></td>
          <td>{r.source}</td><td>{r.status}</td><td>{r.version?.split(":").pop()}</td><td>{r.issues.join(" ") || "Checks passed"}</td></tr>)}</tbody></table></div> :
          <p className="muted">Run a refresh to check this source against the current snapshot.</p>}
      </section>
    </>}
  </>;
}

export default function SourceRefresh({ datasets, initial, onChanged }: {
  datasets: DatasetSummary[]; initial?: string; onChanged: () => void;
}) {
  const [chosen, setChosen] = useState(initial ?? "");
  const dataset = datasets.find(d => d.dataset_id === chosen)?.dataset_id ?? datasets[0]?.dataset_id;
  return <><section className="dashboard-intro dashboard-intro--ambient relative overflow-hidden">
    <NeatMeshBanner opacity={0.82} speed={2.0} />
    <ShineBorder borderWidth={1} duration={16} />
    <div className="relative z-10">
      <h1>Source refreshes</h1>
      <p>Check incoming data before publishing a snapshot for analysis and replay.</p>
    </div>
  </section>
    {dataset ? <><label className="field">Dataset<select value={dataset} onChange={e => setChosen(e.target.value)}>
      {datasets.map(d => <option key={d.dataset_id} value={d.dataset_id}>{d.name}</option>)}</select></label>
      <Settings key={dataset} dataset={dataset} onChanged={onChanged} /></> :
      <p className="notice">Upload a dataset or load a demo in Overview to establish the first snapshot.</p>}</>;
}
