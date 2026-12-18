import { useEffect, useState } from "react";
import { api } from "../api";
import type { Investigation, InvestigationBranch, InvestigationOptions } from "../types";
import { messageOf } from "./modes/shared";
import { BorderBeam } from "./ui-kit/CraftworkMotion";
import { AttractButton } from "./ui-kit/KokonutUI";
import { PatternCraftSurface } from "./ui-kit/PatternCraftSurface";

export default function KpiInvestigation({ replay }: { replay: string }) {
  const [options, setOptions] = useState<InvestigationOptions | null>(null);
  const [dimension, setDimension] = useState("");
  const [branch, setBranch] = useState<InvestigationBranch | null>(null);
  const [note, setNote] = useState("");
  const [report, setReport] = useState<Investigation | null>(null);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  useEffect(() => {
    let live = true;
    api.investigationOptions(replay).then(r => {
      if (live) { setOptions(r); setDimension(r.dimensions[0]?.id ?? ""); }
    }).catch(e => { if (live) setError(messageOf(e)); });
    return () => { live = false; };
  }, [replay]);
  async function open(saved?: number) {
    setBusy(true);
    setError("");
    try {
      if (saved) {
        const r = await api.investigation(replay, saved);
        setReport(r); setDimension(r.dimension); setBranch(r.branch); setNote(r.note);
      } else {
        const r = await api.investigate(replay, { dimension, branch, note });
        setReport(r);
        setOptions(old => old && { ...old, saved: [{ id: r.id, title: r.title }, ...old.saved] });
      }
    } catch (e) { setError(messageOf(e)); }
    finally { setBusy(false); }
  }
  const dimensions = options?.dimensions ?? [];
  return <section className="panel relative overflow-hidden">
    <PatternCraftSurface variant="dashed-top-fade" opacity={0.18} />
    {report && <BorderBeam size={105} duration={9} />}
    <h3 className="relative z-10">Investigate KPI change</h3>
    {error && <p role="alert" className="error-text relative z-10">{error}</p>}
    {options?.reason ? <p className="muted relative z-10">{options.reason}</p> : options && <>
      <p className="relative z-10">Compare every matching row in both snapshots using the saved filters and metric definition.</p>
      <fieldset className="field-stack relative z-10" disabled={busy}>
        {options.saved.length > 0 && <label className="field">Saved investigations<select value="" onChange={e => void open(Number(e.target.value))}>
          <option value="" disabled>Reopen a breakdown</option>{options.saved.map(s => <option key={s.id} value={s.id}>{s.title} (#{s.id})</option>)}</select></label>}
        {branch && <div className="row-wrap"><span>Within {branch.dimension} = {String(branch.value ?? "(missing)")}</span>
          <button className="btn btn--small" onClick={() => setBranch(null)}>Clear drill filter</button></div>}
        <label className="field">Break down by<select value={dimension} onChange={e => setDimension(e.target.value)}>
          {dimensions.filter(d => d.id !== branch?.dimension).map(d => <option key={d.id} value={d.id}>{d.name}</option>)}</select></label>
        <label className="field">Investigation note (optional)<input maxLength={1000} value={note} onChange={e => setNote(e.target.value)} /></label>
        <AttractButton type="button" className="btn btn--primary" onClick={() => void open()}>{busy ? "Loading…" : "Run and save breakdown"}</AttractButton>
      </fieldset>
      {report && <><h4>{report.metric} by {report.dimension}{report.branch && " within " + report.branch.dimension + " = " + String(report.branch.value ?? "(missing)")}</h4>
        <p>Original {report.before} · Replay {report.after} · Net change <strong>{report.delta}</strong></p>
        {report.note && <p>{report.note}</p>}
        <div className="table-wrap"><table className="grid"><thead><tr><th>{report.dimension}</th><th>Original</th><th>Replay</th><th>Change</th><th>Share of net change</th><th>Drill down</th></tr></thead>
          <tbody>{report.rows.map(r => <tr key={JSON.stringify(r.key)}><th>{String(r.key ?? "(missing)")}</th><td>{r.before}</td><td>{r.after}</td>
            <td>{r.delta}</td><td>{r.share === null ? "—" : r.share + "%"}</td>
            <td>{!report.branch && dimensions.length > 1 && <button disabled={busy} className="btn btn--small" onClick={() => {
              setBranch({ dimension: report.dimension, value: r.key });
              setDimension(dimensions.find(d => d.id !== report.dimension)!.id);
            }}>Drill into group</button>}</td></tr>)}</tbody></table></div>
        <p className="muted small">Independent total minus group changes: {report.residual}. Missing groups and empty sums contribute zero. Shares are undefined when the net change is zero.</p>
        <details className="evidence"><summary>Filters and query evidence</summary><pre>{JSON.stringify({filters: report.filters, queries: report.evidence}, null, 2)}</pre></details>
      </>}
    </>}
  </section>;
}
