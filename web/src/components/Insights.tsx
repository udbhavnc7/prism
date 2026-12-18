import { useEffect, useState } from "react";
import type { EChartsOption } from "echarts";

import { api, ApiError } from "../api";
import { formatValue, shortHash } from "../format";
import EChartBox from "./EChartBox";
import { JobProgressBar, pollJob } from "./modes/shared";
import { BorderBeam, NumberTicker } from "./ui-kit/CraftworkMotion";
import { AttractButton } from "./ui-kit/KokonutUI";
import { NeatMeshBanner } from "./ui-kit/NeatMeshBanner";
import { PatternCraftSurface } from "./ui-kit/PatternCraftSurface";
import type {
  DatasetVersion,
  EvidenceClass,
  Insight,
  InsightKind,
  InsightScanPlan,
  InsightScanProposal,
  ScanBundle,
} from "../types";

const KINDS: { value: InsightKind; label: string }[] = [
  { value: "period_change", label: "Period changes" },
  { value: "outlier_group", label: "Outlier groups" },
  { value: "distribution", label: "Distributions" },
  { value: "correlation", label: "Correlations" },
];

function messageOf(error: unknown): string {
  if (error instanceof ApiError || error instanceof Error) return error.message;
  return String(error);
}

interface Props {
  version: DatasetVersion | null;
}

export default function Insights({ version }: Props) {
  const [kinds, setKinds] = useState<InsightKind[]>(KINDS.map((k) => k.value));
  const [proposal, setProposal] = useState<InsightScanProposal | null>(null);
  const [bundle, setBundle] = useState<ScanBundle | null>(null);
  const [busy, setBusy] = useState(false);
  const [jobState, setJobState] = useState<string | null>(null);
  const [jobStage, setJobStage] = useState<string | null>(null);
  const [jobProgress, setJobProgress] = useState<number>(0);
  const [activeJobId, setActiveJobId] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    setProposal(null);
    setBundle(null);
    setError(null);
    setJobState(null);
    setJobStage(null);
    setJobProgress(0);
  }, [version?.id]);

  function toggleKind(kind: InsightKind) {
    setKinds((current) =>
      current.includes(kind) ? current.filter((k) => k !== kind) : [...current, kind],
    );
  }

  async function handlePreview() {
    if (!version) return;
    setError(null);
    setBusy(true);
    setBundle(null);
    setJobState(null);
    try {
      setProposal(await api.previewScan({ dataset_version: version.id, kinds }));
    } catch (caught) {
      setError(messageOf(caught));
    } finally {
      setBusy(false);
    }
  }

  async function handleScan(plan: InsightScanPlan) {
    if (!version) return;
    setError(null);
    setBusy(true);
    setBundle(null);
    setJobState("QUEUED");
    try {
      const submission = await api.submitScan({ dataset_version: version.id, plan });
      if (submission.outcome !== "job" || !submission.job_id || !submission.insight_run_id) {
        throw new Error(
          submission.reason ?? submission.question ?? "The scan request was refused.",
        );
      }
      setActiveJobId(submission.job_id);
      try {
        await pollJob(
          submission.job_id,
          (state, meta) => {
            setJobState(state);
            setJobStage(meta?.stage ?? null);
            setJobProgress(meta?.progress ?? 0);
          },
          "insight scan",
        );
        setBundle(await api.scan(submission.insight_run_id));
      } finally {
        setActiveJobId(null);
      }
    } catch (caught) {
      setError(messageOf(caught));
    } finally {
      setBusy(false);
    }
  }

  return (
    <>
      <section className="panel ask relative overflow-hidden">
        <NeatMeshBanner opacity={0.12} speed={1.4} />
        <label className="ask__label relative z-10">Scan for insights</label>
        <div className="chips">
          {KINDS.map((kind) => (
            <button
              key={kind.value}
              className={`chip-btn ${kinds.includes(kind.value) ? "is-active" : ""}`}
              onClick={() => toggleKind(kind.value)}
              disabled={!version || busy}
              type="button"
            >
              {kind.label}
            </button>
          ))}
        </div>
        <p className="muted small">
          PRISM enumerates candidate analyses over the immutable dataset version, validates the
          sample sizes, corrects for multiple testing and reports only what survives. Descriptive
          findings are kept apart from statistical hypotheses. Nothing runs until you confirm.
        </p>
        <div className="ask__actions">
          <button className="btn btn--soft" onClick={handlePreview} disabled={!version || busy}>
            Preview scan plan
          </button>
        </div>
        <JobProgressBar
          jobState={jobState}
          stage={jobStage}
          progress={jobProgress}
          jobId={activeJobId}
        />
      </section>

      {proposal && proposal.outcome !== "plan" && (
        <section className="panel notice">
          <h3>{proposal.outcome === "clarify" ? "Clarification needed" : "No scan"}</h3>
          <p>{proposal.reason ?? proposal.question ?? "Nothing to scan in this dataset."}</p>
        </section>
      )}

      {proposal?.plan && (
        <section className="panel">
          <h3>
            Proposed scan plan <span className="muted">— nothing has been executed yet</span>
          </h3>
          <ScanPlanSummary plan={proposal.plan} version={version} />
          {proposal.withheld.length > 0 && (
            <>
              <h3 className="spacer-top">Kept out of the scan</h3>
              <ul className="notes">
                {proposal.withheld.map((note, index) => (
                  <li key={index}>{note}</li>
                ))}
              </ul>
            </>
          )}
          <div className="ask__actions">
            <AttractButton
              className="btn btn--primary"
              onClick={() => handleScan(proposal.plan as InsightScanPlan)}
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

      {bundle?.run && <ScanReport bundle={bundle} />}
    </>
  );
}

function ScanPlanSummary({
  plan,
  version,
}: {
  plan: InsightScanPlan;
  version: DatasetVersion | null;
}) {
  const nameOf = (id: string | null) =>
    id ? version?.columns.find((c) => c.id === id)?.name ?? id : "—";
  return (
    <dl className="kv-list">
      <div className="kv">
        <dt>Kinds</dt>
        <dd>{plan.kinds.join(", ") || "—"}</dd>
      </div>
      <div className="kv">
        <dt>Temporal column</dt>
        <dd>{nameOf(plan.temporal_column)}</dd>
      </div>
      <div className="kv">
        <dt>Measures</dt>
        <dd>{plan.measure_columns.map(nameOf).join(", ") || "—"}</dd>
      </div>
      <div className="kv">
        <dt>Dimensions</dt>
        <dd>{plan.dimension_columns.map(nameOf).join(", ") || "—"}</dd>
      </div>
      <div className="kv">
        <dt>Min group size</dt>
        <dd>{plan.min_group_size ?? "default"}</dd>
      </div>
      <div className="kv">
        <dt>Significance level</dt>
        <dd>α = {plan.alpha ?? "default"}</dd>
      </div>
      <div className="kv">
        <dt>Result cap</dt>
        <dd>{plan.max_insights ?? "default"} findings</dd>
      </div>
    </dl>
  );
}

function ScanReport({ bundle }: { bundle: ScanBundle }) {
  const { run, evidence } = bundle;
  const manifest = run.manifest;
  const descriptive = run.insights.filter((i) => i.evidence_class === "descriptive");
  const hypotheses = run.insights.filter((i) => i.evidence_class === "hypothesis");

  return (
    <section className="panel result relative overflow-hidden">
      <PatternCraftSurface variant="dot-matrix-fade" opacity={0.22} />
      <BorderBeam size={110} duration={9} />
      <div className="result__head relative z-10">
        <h2>Insight scan</h2>
        <span className="chip chip--accent">{run.kinds.length} kinds</span>
        {manifest && (
          <span className="chip">
            <NumberTicker value={manifest.candidates_tested} /> candidates tested
          </span>
        )}
        {manifest && (
          <span className="chip chip--warn">
            <NumberTicker value={manifest.reported} /> reported
          </span>
        )}
      </div>

      {run.explanation && <p className="explanation">{run.explanation}</p>}

      {manifest && (
        <div className="metric-grid">
          <Stat label="Candidates executed" value={formatValue(manifest.candidates_tested)} sub="" />
          <Stat
            label="Tests corrected"
            value={formatValue(manifest.tests_corrected)}
            sub={`α = ${manifest.alpha}`}
          />
          <Stat
            label="Significant before correction"
            value={formatValue(manifest.significant_before)}
            sub="pre-correction count"
          />
          <Stat label="Reported" value={formatValue(manifest.reported)} sub="after correction" />
        </div>
      )}

      {run.insights.length === 0 ? (
        <p className="muted">
          No candidate cleared its bar after correction, so the scan reports no findings rather
          than a weak one.
        </p>
      ) : (
        <>
          <EChartBox
            height={Math.min(340, Math.max(180, run.insights.slice(0, 10).length * 34 + 60))}
            className="chart chart--compact"
            buildOption={(colors): EChartsOption => {
              const top = [...run.insights].slice(0, 10).reverse();
              return {
                title: {
                  text: "Ranked findings by statistical score",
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
                grid: { left: 190, right: 24, top: 38, bottom: 28 },
                xAxis: {
                  type: "value",
                  axisLabel: { color: colors.muted, fontSize: 11 },
                  splitLine: { lineStyle: { color: colors.line } },
                },
                yAxis: {
                  type: "category",
                  data: top.map((i) => (i.title.length > 26 ? `${i.title.slice(0, 24)}…` : i.title)),
                  axisLabel: { color: colors.muted, fontSize: 11 },
                },
                series: [
                  {
                    type: "bar",
                    data: top.map((i) => ({
                      value: Number(i.score.toFixed(3)),
                      itemStyle: {
                        color: i.evidence_class === "hypothesis" ? colors.warn : colors.ok,
                        borderRadius: [0, 6, 6, 0],
                      },
                    })),
                  },
                ],
              };
            }}
          />
          {descriptive.length > 0 && (
            <>
              <h3 className="spacer-top">
                Descriptive findings <span className="muted">— observed, not tested</span>
              </h3>
              <InsightList insights={descriptive} />
            </>
          )}
          {hypotheses.length > 0 && (
            <>
              <h3 className="spacer-top">
                Hypotheses <span className="muted">— associations to investigate</span>
              </h3>
              <InsightList insights={hypotheses} />
            </>
          )}
        </>
      )}

      <details className="evidence">
        <summary>Evidence &amp; provenance</summary>
        <dl className="kv-list">
          <div className="kv">
            <dt>Insight run</dt>
            <dd className="mono break">{run.id}</dd>
          </div>
          <div className="kv">
            <dt>Dataset version</dt>
            <dd className="mono break">{run.dataset_version}</dd>
          </div>
          <div className="kv">
            <dt>Dataset hash</dt>
            <dd className="mono">{shortHash(run.dataset_hash)}</dd>
          </div>
          <div className="kv">
            <dt>Plan hash</dt>
            <dd className="mono">{shortHash(run.plan_hash)}</dd>
          </div>
          {manifest && manifest.periods.length > 0 && (
            <div className="kv">
              <dt>Periods</dt>
              <dd>{manifest.periods.join("; ")}</dd>
            </div>
          )}
          {manifest && manifest.cutoff_q != null && (
            <div className="kv">
              <dt>Largest reported q</dt>
              <dd className="mono">{formatValue(manifest.cutoff_q)}</dd>
            </div>
          )}
          <div className="kv">
            <dt>Queries executed</dt>
            <dd>{run.queries.length}</dd>
          </div>
          {Object.keys(run.library_versions).length > 0 && (
            <div className="kv">
              <dt>Library versions</dt>
              <dd className="mono small">
                {Object.entries(run.library_versions)
                  .map(([name, version]) => `${name} ${version}`)
                  .join(" · ")}
              </dd>
            </div>
          )}
        </dl>
        {evidence && evidence.queries.length > 0 && (
          <details className="evidence">
            <summary>Parameterized SQL ({evidence.queries.length})</summary>
            {evidence.queries.map((sql, index) => (
              <pre className="sql" key={index}>
                {sql}
              </pre>
            ))}
          </details>
        )}
      </details>

      {run.warnings.length > 0 && (
        <ul className="warnings">
          {run.warnings.map((warning, index) => (
            <li key={index}>{warning}</li>
          ))}
        </ul>
      )}
    </section>
  );
}

function Stat({ label, value, sub }: { label: string; value: string; sub: string }) {
  return (
    <div className="metric">
      <span className="metric__label">{label}</span>
      <span className="metric__value">{value}</span>
      <span className="metric__sub">{sub}</span>
    </div>
  );
}

function InsightList({ insights }: { insights: Insight[] }) {
  return (
    <ul className="insight-list">
      {insights.map((insight) => (
        <InsightCard key={insight.id} insight={insight} />
      ))}
    </ul>
  );
}

const CLASS_LABEL: Record<EvidenceClass, string> = {
  descriptive: "descriptive",
  hypothesis: "hypothesis",
};

function InsightCard({ insight }: { insight: Insight }) {
  const classChip =
    insight.evidence_class === "hypothesis" ? "chip chip--warn" : "chip chip--ok";
  return (
    <li className={`insight insight--${insight.evidence_class}`}>
      <div className="insight__head">
        <span className="insight__title">{insight.title}</span>
        <span className={classChip}>{CLASS_LABEL[insight.evidence_class]}</span>
        <span className="chip">{insight.kind.replace(/_/g, " ")}</span>
        <span className="muted small">score {insight.score.toFixed(3)}</span>
      </div>
      <p className="insight__statement">{insight.statement}</p>
      <div className="insight__meta">
        <span>
          n {formatValue(insight.n_a)}
          {insight.n_b != null ? ` vs ${formatValue(insight.n_b)}` : ""}
        </span>
        {insight.effect_size != null && insight.effect_label && (
          <span>
            {insight.effect_label} {formatValue(insight.effect_size)}
          </span>
        )}
        {insight.p_value != null && <span>p {formatValue(insight.p_value)}</span>}
        {insight.q_value != null && <span>q {formatValue(insight.q_value)}</span>}
      </div>
      {insight.caveats.map((caveat, index) => (
        <p className="muted small" key={index}>
          {caveat}
        </p>
      ))}
    </li>
  );
}
