import { useEffect, useState } from "react";
import type { EChartsOption } from "echarts";

import { api } from "../api";
import { formatValue } from "../format";
import EChartBox from "./EChartBox";
import { BorderBeam } from "./ui-kit/CraftworkMotion";
import { AttractButton } from "./ui-kit/KokonutUI";
import { PatternCraftSurface } from "./ui-kit/PatternCraftSurface";
import type { ClusterBundle, ClusterPlan, ClusterProposal, DatasetVersion } from "../types";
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

interface Props {
  version: DatasetVersion | null;
}

export default function Clusters({ version }: Props) {
  const [features, setFeatures] = useState<string[]>([]);
  const [k, setK] = useState("");
  const [proposal, setProposal] = useState<ClusterProposal | null>(null);
  const [bundle, setBundle] = useState<ClusterBundle | null>(null);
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
    setFeatures([]);
    void api
      .clusters()
      .then((data) => setHistory(data.runs))
      .catch(() => setHistory([]));
  }, [version?.id]);

  async function refreshHistory() {
    try {
      setHistory((await api.clusters()).runs);
    } catch {
      // History is optional.
    }
  }

  function toggleFeature(id: string) {
    setFeatures((current) =>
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
        await api.previewCluster({
          dataset_version: version.id,
          features: features.length ? features : null,
          n_clusters: k ? Number(k) : null,
        }),
      );
    } catch (caught) {
      setError(messageOf(caught));
    } finally {
      setBusy(false);
    }
  }

  async function handleRun(plan: ClusterPlan) {
    if (!version) return;
    setError(null);
    setBusy(true);
    setBundle(null);
    setJobState("QUEUED");
    try {
      const submission = await api.submitCluster({ dataset_version: version.id, plan });
      if (submission.outcome !== "job" || !submission.job_id || !submission.cluster_run_id) {
        throw new Error(submission.reason ?? submission.question ?? "The clustering was refused.");
      }
      setActiveJobId(submission.job_id);
      await pollJob(submission.job_id, setJobState, "clustering");
      setBundle(await api.cluster(submission.cluster_run_id));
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
      setBundle(await api.cluster(runId));
    } catch (caught) {
      setError(messageOf(caught));
    } finally {
      setBusy(false);
    }
  }

  const candidates =
    version?.columns.filter((c) => NUMERIC.has(c.dtype) && c.role !== "identifier") ?? [];
  const nameOf = (id: string) =>
    version?.columns.find((c) => c.id === id)?.name ?? id;

  return (
    <>
      <section className="panel ask">
        <h2>Clustering</h2>
        <p className="muted small">
          Groups are descriptive, not causal. PRISM loads a bounded numeric feature matrix,
          searches a limited range of k and reports the centroids in the original feature units.
          No clustering runs until you confirm the proposed plan.
        </p>
        <label className="ask__label">Numeric features</label>
        {candidates.length === 0 ? (
          <p className="muted small">This dataset has no numeric columns to cluster.</p>
        ) : (
          <div className="chips">
            {candidates.map((column) => (
              <button
                key={column.id}
                type="button"
                className={features.includes(column.id) ? "chip chip--accent" : "chip"}
                onClick={() => toggleFeature(column.id)}
                disabled={busy}
              >
                {column.name}
              </button>
            ))}
          </div>
        )}
        <div className="field-row">
          <label className="field">
            <span>Number of clusters (k)</span>
            <input
              className="text-input"
              type="number"
              min="2"
              value={k}
              placeholder="auto (bounded search)"
              onChange={(e) => setK(e.target.value)}
              disabled={!version || busy}
            />
          </label>
          <div className="field">
            <span>Selected features</span>
            <span className="small">{features.length ? features.map(nameOf).join(", ") : "auto"}</span>
          </div>
        </div>
        <div className="ask__actions">
          <button className="btn btn--soft" onClick={() => void handlePreview()} disabled={!version || busy}>
            Preview cluster plan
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
          noun="clustering"
        />
      )}

      {proposal?.plan && (
        <section className="panel">
          <div className="result__head">
            <h3>Proposed clustering</h3>
            <span className="muted">— nothing has been executed yet</span>
          </div>
          <dl className="kv-list">
            <div className="kv">
              <dt>Features</dt>
              <dd>{proposal.plan.features.map(nameOf).join(", ") || "auto"}</dd>
            </div>
            <div className="kv">
              <dt>Clusters (k)</dt>
              <dd>{formatValue(proposal.plan.n_clusters)}</dd>
            </div>
          </dl>
          <ProposalNotes {...proposal} />
          <div className="ask__actions">
            <AttractButton
              type="button"
              className="btn btn--primary"
              onClick={() => void handleRun(proposal.plan as ClusterPlan)}
              disabled={busy}
            >
              {busy ? "Clustering…" : "Run this clustering"}
            </AttractButton>
          </div>
        </section>
      )}

      {error && (
        <section className="panel error">
          <strong>Error:</strong> {error}
        </section>
      )}

      {bundle?.run && <ClusterReport bundle={bundle} version={version} />}
      <RunHistory runs={history} onOpen={(id) => void handleOpen(id)} label="cluster" />
    </>
  );
}

function ClusterReport({ bundle, version }: { bundle: ClusterBundle; version: DatasetVersion | null }) {
  const { run, evidence } = bundle;
  const manifest = run.manifest;
  const names = run.feature_names.length
    ? run.feature_names
    : run.features.map((id) => version?.columns.find((c) => c.id === id)?.name ?? id);

  return (
    <section className="panel result relative overflow-hidden">
      <PatternCraftSurface variant="dashed-top-fade" opacity={0.18} />
      <BorderBeam size={110} duration={9} />
      <div className="result__head relative z-10">
        <h2>Clustering</h2>
        <span className="chip chip--accent">{run.k} clusters</span>
        <span className="chip">{manifest?.k_selected_by ?? "selected k"}</span>
      </div>

      {run.explanation && <p className="explanation">{run.explanation}</p>}

      {manifest && (
        <div className="metric-grid">
          <Metric label="Rows used" value={formatValue(manifest.rows_used)} sub={`${formatValue(manifest.rows_dropped)} dropped`} />
          <Metric label="Silhouette" value={formatValue(manifest.silhouette)} sub="cluster separation" />
          <Metric label="Inertia" value={formatValue(manifest.inertia)} sub="within-cluster spread" />
          <Metric label="Features" value={formatValue(manifest.features.length)} />
        </div>
      )}

      {(run.k_candidates.length > 0 || run.clusters.length > 0) && (
        <div className="chart-grid-2 spacer-top-sm">
          {run.k_candidates.length > 0 && (
            <EChartBox
              height={250}
              className="chart chart--compact"
              buildOption={(colors): EChartsOption => ({
                title: {
                  text: "Silhouette across candidate k",
                  textStyle: { color: colors.ink, fontSize: 13, fontWeight: 600 },
                  left: 8,
                  top: 4,
                },
                tooltip: {
                  trigger: "axis",
                  backgroundColor: colors.panelRaised,
                  borderColor: colors.line,
                  textStyle: { color: colors.ink, fontSize: 12 },
                },
                grid: { left: 48, right: 20, top: 40, bottom: 32 },
                xAxis: {
                  type: "category",
                  data: run.k_candidates.map((c) => `k=${c.k}`),
                  axisLabel: { color: colors.muted, fontSize: 11 },
                },
                yAxis: {
                  type: "value",
                  axisLabel: { color: colors.muted, fontSize: 11 },
                  splitLine: { lineStyle: { color: colors.line } },
                },
                series: [
                  {
                    type: "line",
                    smooth: true,
                    symbolSize: 8,
                    data: run.k_candidates.map((c) => Number((c.silhouette ?? 0).toFixed(4))),
                    lineStyle: { color: colors.accent, width: 2.4 },
                    itemStyle: { color: colors.accent },
                    areaStyle: { color: colors.accent, opacity: 0.12 },
                  },
                ],
              })}
            />
          )}
          {run.clusters.length > 0 && (
            <EChartBox
              height={250}
              className="chart chart--compact"
              buildOption={(colors): EChartsOption => ({
                title: {
                  text: "Cluster size distribution",
                  textStyle: { color: colors.ink, fontSize: 13, fontWeight: 600 },
                  left: 8,
                  top: 4,
                },
                tooltip: {
                  trigger: "axis",
                  backgroundColor: colors.panelRaised,
                  borderColor: colors.line,
                  textStyle: { color: colors.ink, fontSize: 12 },
                },
                grid: { left: 52, right: 20, top: 40, bottom: 32 },
                xAxis: {
                  type: "category",
                  data: run.clusters.map((c) => `Cluster ${c.cluster}`),
                  axisLabel: { color: colors.muted, fontSize: 11 },
                },
                yAxis: {
                  type: "value",
                  axisLabel: { color: colors.muted, fontSize: 11 },
                  splitLine: { lineStyle: { color: colors.line } },
                },
                series: [
                  {
                    type: "bar",
                    data: run.clusters.map((c, idx) => ({
                      value: c.size,
                      itemStyle: {
                        color: colors.palette[idx % colors.palette.length],
                        borderRadius: [6, 6, 0, 0],
                      },
                    })),
                  },
                ],
              })}
            />
          )}
        </div>
      )}

      <h3 className="spacer-top">k search</h3>
      {run.k_candidates.length === 0 ? (
        <p className="muted">No candidate k values were scored.</p>
      ) : (
        <div className="table-wrap">
          <table className="grid">
            <thead>
              <tr>
                <th className="num">k</th>
                <th className="num">Silhouette</th>
                <th className="num">Inertia</th>
              </tr>
            </thead>
            <tbody>
              {run.k_candidates.map((candidate) => (
                <tr key={candidate.k} className={candidate.k === run.k ? "row--selected" : ""}>
                  <td className="num">
                    {candidate.k}
                    {candidate.k === run.k && <span className="chip chip--ok">selected</span>}
                  </td>
                  <td className="num">{formatValue(candidate.silhouette)}</td>
                  <td className="num">{formatValue(candidate.inertia)}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}

      <h3 className="spacer-top">Cluster centroids</h3>
      {run.clusters.length === 0 ? (
        <p className="muted">No clusters were produced.</p>
      ) : (
        <div className="table-wrap">
          <table className="grid">
            <thead>
              <tr>
                <th className="num">Cluster</th>
                <th className="num">Rows</th>
                <th className="num">Share</th>
                {names.map((name, index) => (
                  <th className="num" key={index}>
                    {name}
                  </th>
                ))}
              </tr>
            </thead>
            <tbody>
              {run.clusters.map((cluster) => (
                <tr key={cluster.cluster}>
                  <td className="num">{cluster.cluster}</td>
                  <td className="num">{formatValue(cluster.size)}</td>
                  <td className="num">{(cluster.share * 100).toFixed(1)}%</td>
                  {names.map((name, index) => (
                    <td className="num" key={index}>
                      {formatValue(cluster.centroids[name] ?? cluster.centroids[run.features[index]])}
                    </td>
                  ))}
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}

      <NoteList title="Stated assumptions" notes={manifest?.assumptions ?? []} />
      <Warnings warnings={run.warnings.length ? run.warnings : (manifest?.warnings ?? [])} />

      <Evidence
        label="Cluster run"
        id={run.id}
        versions={[{ label: "Dataset version", value: run.dataset_version }]}
        datasetHash={run.dataset_hash}
        planHash={run.plan_hash}
        queries={evidence?.queries ?? run.queries}
        extra={
          manifest ? (
            <div className="kv">
              <dt>Score basis</dt>
              <dd>{manifest.k_selected_by}</dd>
            </div>
          ) : undefined
        }
      />
    </section>
  );
}
