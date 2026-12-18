import { useCallback, useEffect, useMemo, useState } from "react";
import type { EChartsOption } from "echarts";

import { api, ApiError } from "../api";
import { formatValue, metricLabel, shortHash } from "../format";
import EChartBox from "./EChartBox";
import { PredictTester } from "./Registry";
import { BorderBeam, NumberTicker } from "./ui-kit/CraftworkMotion";
import { AttractButton } from "./ui-kit/KokonutUI";
import { PatternCraftSurface } from "./ui-kit/PatternCraftSurface";
import { JobProgressBar, pollJob } from "./modes/shared";
import type {
  CalibrationCurve,
  CandidateResult,
  CurveData,
  DatasetVersion,
  MLCatalog,
  ModelVersion,
  ResidualPoint,
  SplitStrategy,
  TrainPlan,
  TrainPlanProposal,
  TrainRun,
  TrainingBundle,
} from "../types";

const MAX_IMPORTANCES = 12;

function messageOf(error: unknown): string {
  if (error instanceof ApiError || error instanceof Error) return error.message;
  return String(error);
}

function inferTaskFromTarget(
  version: DatasetVersion | null,
  targetId: string,
): "classification" | "regression" {
  const col = version?.columns.find((c) => c.id === targetId);
  if (!col) return "classification";
  if (col.dtype === "boolean" || col.dtype === "string") return "classification";
  if ((col.distinct_count ?? 999) <= 12 && col.role !== "measure") return "classification";
  if (col.dtype === "integer" && (col.distinct_count ?? 999) <= 2) return "classification";
  return "regression";
}

interface Props {
  version: DatasetVersion | null;
  suggestedTarget?: string | null;
  onOpenRegistry?: () => void;
  onTrained?: () => void;
}

export default function MLStudio({
  version,
  suggestedTarget,
  onOpenRegistry,
  onTrained,
}: Props) {
  const [catalog, setCatalog] = useState<MLCatalog | null>(null);
  const [target, setTarget] = useState("");
  const [task, setTask] = useState<"" | "classification" | "regression">("");
  const [splitStrategy, setSplitStrategy] = useState<"" | SplitStrategy>("");
  const [testSize, setTestSize] = useState(0.2);
  const [cvFolds, setCvFolds] = useState(5);
  const [primaryMetric, setPrimaryMetric] = useState("");
  const [selectedCandidates, setSelectedCandidates] = useState<string[]>([]);
  const [groupColumn, setGroupColumn] = useState("");
  const [timeColumn, setTimeColumn] = useState("");
  const [subgroupColumn, setSubgroupColumn] = useState("");

  const [proposal, setProposal] = useState<TrainPlanProposal | null>(null);
  const [draftPlan, setDraftPlan] = useState<TrainPlan | null>(null);
  const [bundle, setBundle] = useState<TrainingBundle | null>(null);
  const [busy, setBusy] = useState(false);
  const [jobState, setJobState] = useState<string | null>(null);
  const [jobStage, setJobStage] = useState<string | null>(null);
  const [jobProgress, setJobProgress] = useState<number>(0);
  const [activeJobId, setActiveJobId] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [models, setModels] = useState<ModelVersion[]>([]);
  const [openModel, setOpenModel] = useState<string | null>(null);

  const loadModels = useCallback(async () => {
    try {
      const data = await api.models();
      setModels(data.models);
    } catch {
      // Registry starts empty if API unavailable.
    }
  }, []);

  useEffect(() => {
    void api
      .mlCatalog()
      .then(setCatalog)
      .catch(() => {});
    void loadModels();
  }, [loadModels]);

  useEffect(() => {
    setProposal(null);
    setDraftPlan(null);
    setBundle(null);
    setError(null);
    setJobState(null);
    setJobStage(null);
    setJobProgress(0);

    if (version && suggestedTarget) {
      const match = version.columns.find(
        (c) => c.id === suggestedTarget || c.name.toLowerCase() === suggestedTarget.toLowerCase(),
      );
      setTarget(match?.id ?? "");
    } else {
      setTarget("");
    }
  }, [version?.id, suggestedTarget]);

  const effectiveTask: "classification" | "regression" = useMemo(() => {
    if (task) return task;
    return target ? inferTaskFromTarget(version, target) : "classification";
  }, [task, target, version]);

  const taskCatalog = catalog ? catalog[effectiveTask] : null;

  useEffect(() => {
    if (!taskCatalog) return;
    setSelectedCandidates(taskCatalog.default_candidates);
    setPrimaryMetric("");
  }, [effectiveTask, taskCatalog]);

  const dimensions = useMemo(
    () => version?.columns.filter((c) => c.role === "dimension" && c.id !== target) ?? [],
    [version, target],
  );
  const temporals = useMemo(
    () => version?.columns.filter((c) => c.role === "temporal" && c.id !== target) ?? [],
    [version, target],
  );

  function toggleCandidate(key: string) {
    setSelectedCandidates((prev) =>
      prev.includes(key) ? (prev.length > 1 ? prev.filter((k) => k !== key) : prev) : [...prev, key],
    );
  }

  async function handlePreview() {
    if (!version || !target) return;
    setError(null);
    setBusy(true);
    setBundle(null);
    setJobState(null);
    setJobStage(null);
    setJobProgress(0);
    try {
      const res = await api.previewTraining({
        dataset_version: version.id,
        target,
        task: task || null,
        primary_metric: primaryMetric || null,
        candidates: selectedCandidates.length > 0 ? selectedCandidates : undefined,
        split_strategy: splitStrategy || null,
        group_column: splitStrategy === "group" && groupColumn ? groupColumn : null,
        time_column: splitStrategy === "time" && timeColumn ? timeColumn : null,
        cv_folds: cvFolds,
        test_size: testSize,
        subgroup_column: subgroupColumn || null,
      });
      setProposal(res);
      setDraftPlan(res.plan ? structuredClone(res.plan) : null);
    } catch (caught) {
      setError(messageOf(caught));
    } finally {
      setBusy(false);
    }
  }

  function toggleFeatureInDraft(colId: string) {
    if (!draftPlan) return;
    const copy = structuredClone(draftPlan);
    if (copy.feature_columns.includes(colId)) {
      if (copy.feature_columns.length <= 1) return;
      copy.feature_columns = copy.feature_columns.filter((c) => c !== colId);
      if (!copy.exclude_columns.includes(colId)) copy.exclude_columns.push(colId);
    } else {
      copy.feature_columns.push(colId);
      copy.exclude_columns = copy.exclude_columns.filter((c) => c !== colId);
    }
    setDraftPlan(copy);
  }

  async function handleTrain(plan: TrainPlan) {
    if (!version) return;
    setError(null);
    setBusy(true);
    setBundle(null);
    setJobState("QUEUED");
    setJobStage("submitting");
    setJobProgress(8);
    try {
      const submission = await api.submitTraining({
        dataset_version: version.id,
        plan,
      });
      if (submission.outcome !== "job" || !submission.job_id || !submission.train_run_id) {
        throw new Error(submission.reason ?? submission.question ?? "Training could not start.");
      }
      setActiveJobId(submission.job_id);
      await pollJob(
        submission.job_id,
        (state, meta) => {
          setJobState(state);
          setJobStage(meta?.stage ?? null);
          setJobProgress(meta?.progress ?? 0);
        },
        "training job",
        300_000,
      );
      const result = await api.training(submission.train_run_id);
      setBundle(result);
      await loadModels();
      if (result.model) setOpenModel(result.model.id);
      onTrained?.();
    } catch (caught) {
      setError(messageOf(caught));
    } finally {
      setActiveJobId(null);
      setBusy(false);
    }
  }

  const columnsById = useMemo(() => {
    const map = new Map<string, string>();
    for (const c of version?.columns ?? []) map.set(c.id, c.name);
    return map;
  }, [version]);

  return (
    <>
      <section className="panel ask relative overflow-hidden">
        {(busy || Boolean(target)) && <BorderBeam size={115} duration={11} />}
        <div className="ask__top-row">
          <div>
            <h2>ML Studio — Leakage-Aware AutoML</h2>
            <p className="muted small">
              Two-stage gate: configure split, CV &amp; candidates → inspect leakage/preprocessing plan →
              train inside strict Pipeline CV with one-shot holdout evaluation.
            </p>
          </div>
          {onOpenRegistry && (
            <button type="button" className="btn btn--soft btn--small" onClick={onOpenRegistry}>
              Model Registry ({models.length}) →
            </button>
          )}
        </div>

        <div className="field-row">
          <div className="field">
            <label className="small muted" htmlFor="target">
              Target column
            </label>
            <select
              id="target"
              value={target}
              disabled={!version || busy}
              onChange={(event) => {
                setTarget(event.target.value);
                setProposal(null);
                setDraftPlan(null);
              }}
            >
              <option value="">
                {version ? "Choose a column to predict…" : "Upload or load a dataset to begin."}
              </option>
              {version?.columns.map((column) => (
                <option key={column.id} value={column.id}>
                  {column.name} · {column.role} ({column.dtype})
                </option>
              ))}
            </select>
          </div>

          <div className="field">
            <label className="small muted" htmlFor="task">
              Task
            </label>
            <select
              id="task"
              value={task}
              disabled={!version || busy}
              onChange={(event) =>
                setTask(event.target.value as "" | "classification" | "regression")
              }
            >
              <option value="">Auto ({effectiveTask})</option>
              <option value="classification">Classification</option>
              <option value="regression">Regression</option>
            </select>
          </div>

          <div className="field">
            <label className="small muted" htmlFor="ml-metric">
              Primary metric
            </label>
            <select
              id="ml-metric"
              value={primaryMetric}
              disabled={!version || busy}
              onChange={(e) => setPrimaryMetric(e.target.value)}
            >
              <option value="">
                Default ({taskCatalog ? metricLabel(taskCatalog.default_metric) : "auto"})
              </option>
              {taskCatalog?.metrics.map((m) => (
                <option key={m.key} value={m.key}>
                  {m.label} ({m.higher_is_better ? "higher better" : "lower better"})
                </option>
              ))}
            </select>
          </div>
        </div>

        <div className="field-row spacer-top-sm">
          <div className="field">
            <label className="small muted" htmlFor="ml-split">
              Split strategy
            </label>
            <select
              id="ml-split"
              value={splitStrategy}
              disabled={!version || busy}
              onChange={(e) => setSplitStrategy(e.target.value as "" | SplitStrategy)}
            >
              <option value="">Auto (stratified/time/random)</option>
              <option value="stratified">Stratified holdout</option>
              <option value="random">Random holdout</option>
              <option value="time">Chronological time split</option>
              <option value="group">Group-disjoint split</option>
            </select>
          </div>

          {splitStrategy === "time" && (
            <div className="field">
              <label className="small muted" htmlFor="ml-time-col">
                Time column
              </label>
              <select
                id="ml-time-col"
                value={timeColumn}
                onChange={(e) => setTimeColumn(e.target.value)}
              >
                <option value="">Auto temporal column</option>
                {temporals.map((c) => (
                  <option key={c.id} value={c.id}>
                    {c.name}
                  </option>
                ))}
              </select>
            </div>
          )}

          {splitStrategy === "group" && (
            <div className="field">
              <label className="small muted" htmlFor="ml-group-col">
                Group ID column
              </label>
              <select
                id="ml-group-col"
                value={groupColumn}
                onChange={(e) => setGroupColumn(e.target.value)}
              >
                <option value="">Select group column…</option>
                {version?.columns
                  .filter((c) => c.id !== target)
                  .map((c) => (
                    <option key={c.id} value={c.id}>
                      {c.name}
                    </option>
                  ))}
              </select>
            </div>
          )}

          <div className="field">
            <label className="small muted" htmlFor="ml-holdout">
              Holdout split
            </label>
            <select
              id="ml-holdout"
              value={testSize}
              disabled={!version || busy}
              onChange={(e) => setTestSize(Number(e.target.value))}
            >
              <option value={0.15}>85% train / 15% test</option>
              <option value={0.2}>80% train / 20% test</option>
              <option value={0.25}>75% train / 25% test</option>
              <option value={0.3}>70% train / 30% test</option>
            </select>
          </div>

          <div className="field">
            <label className="small muted" htmlFor="ml-cv">
              CV folds
            </label>
            <select
              id="ml-cv"
              value={cvFolds}
              disabled={!version || busy}
              onChange={(e) => setCvFolds(Number(e.target.value))}
            >
              {[3, 4, 5, 8, 10].map((k) => (
                <option key={k} value={k}>
                  {k}-fold CV
                </option>
              ))}
            </select>
          </div>

          <div className="field">
            <label className="small muted" htmlFor="ml-subgroup">
              Fairness slice (optional)
            </label>
            <select
              id="ml-subgroup"
              value={subgroupColumn}
              disabled={!version || busy}
              onChange={(e) => setSubgroupColumn(e.target.value)}
            >
              <option value="">None</option>
              {dimensions.map((d) => (
                <option key={d.id} value={d.id}>
                  {d.name}
                </option>
              ))}
            </select>
          </div>
        </div>

        {taskCatalog && (
          <div className="candidate-picker">
            <span className="small muted">Candidate estimators:</span>
            <div className="chips">
              {taskCatalog.candidates.map((cand) => {
                const active = selectedCandidates.includes(cand.key);
                return (
                  <button
                    key={cand.key}
                    type="button"
                    disabled={busy}
                    className={`chip-btn ${active ? "is-active" : ""}`}
                    onClick={() => toggleCandidate(cand.key)}
                  >
                    {cand.label}
                  </button>
                );
              })}
            </div>
          </div>
        )}

        <div className="ask__actions">
          <AttractButton
            onClick={handlePreview}
            disabled={!version || !target || busy}
          >
            Inspect leakage &amp; preview plan
          </AttractButton>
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
          <h3>{proposal.outcome === "clarify" ? "Clarification needed" : "Cannot build plan"}</h3>
          <p>
            {proposal.reason ??
              proposal.question ??
              "The target needs to be more specific before a plan can be proposed."}
          </p>
        </section>
      )}

      {proposal?.plan && draftPlan && (
        <section className="panel">
          <h3>
            Leakage Gate &amp; Training Approval{" "}
            <span className="muted">— nothing has been trained yet</span>
          </h3>
          <PlanSummary
            plan={draftPlan}
            proposal={proposal}
            version={version}
            columnsById={columnsById}
            onToggleFeature={toggleFeatureInDraft}
          />
          <div className="ask__actions">
            <button
              className="btn btn--primary"
              onClick={() => handleTrain(draftPlan)}
              disabled={busy}
            >
              {busy ? "Training…" : "Confirm & train Pipeline CV"}
            </button>
          </div>
        </section>
      )}

      {error && (
        <section className="panel error">
          <strong>Error:</strong> {error}
        </section>
      )}

      {bundle?.run && <RunReport bundle={bundle} />}

      <ModelRegistry
        models={models}
        openModel={openModel}
        onToggle={(id) => setOpenModel(openModel === id ? null : id)}
      />
    </>
  );
}

function PlanSummary({
  plan,
  proposal,
  version,
  columnsById,
  onToggleFeature,
}: {
  plan: TrainPlan;
  proposal: TrainPlanProposal;
  version: DatasetVersion | null;
  columnsById: Map<string, string>;
  onToggleFeature: (colId: string) => void;
}) {
  const allNonTarget = (version?.columns ?? []).filter((c) => c.id !== plan.target_column);

  return (
    <div className="plan">
      <dl className="kv-list">
        <div className="kv">
          <dt>Task</dt>
          <dd>
            <strong>{plan.task}</strong> predicting{" "}
            <span className="mono">{columnsById.get(plan.target_column) ?? plan.target_column}</span>
          </dd>
        </div>
        <div className="kv">
          <dt>Split</dt>
          <dd>
            {plan.split.strategy} ({Math.round((1 - plan.split.test_size) * 100)}/
            {Math.round(plan.split.test_size * 100)})
            {plan.split.group_column
              ? ` on ${columnsById.get(plan.split.group_column) ?? plan.split.group_column}`
              : ""}
            {plan.split.time_column
              ? ` ordered by ${columnsById.get(plan.split.time_column) ?? plan.split.time_column}`
              : ""}
          </dd>
        </div>
        <div className="kv">
          <dt>CV &amp; metric</dt>
          <dd>
            {plan.cv_folds}-fold CV scored by{" "}
            <strong>{metricLabel(plan.primary_metric ?? "")}</strong>
          </dd>
        </div>
        <div className="kv">
          <dt>Candidates</dt>
          <dd className="mono">{plan.candidates.join(", ")}</dd>
        </div>
        {plan.subgroup_column && (
          <div className="kv">
            <dt>Fairness slice</dt>
            <dd className="mono">{columnsById.get(plan.subgroup_column) ?? plan.subgroup_column}</dd>
          </div>
        )}
      </dl>

      {proposal.leakage_warnings && proposal.leakage_warnings.length > 0 && (
        <div className="callout callout--warn spacer-top-sm">
          <strong>Leakage alerts</strong>
          <ul>
            {proposal.leakage_warnings.map((w, i) => (
              <li key={i}>{w}</li>
            ))}
          </ul>
        </div>
      )}

      <div className="spacer-top-sm">
        <span className="small muted">
          Toggle included features ({plan.feature_columns.length} selected,{" "}
          {plan.exclude_columns.length} withheld):
        </span>
        <div className="feature-toggle-grid">
          {allNonTarget.map((col) => {
            const included = plan.feature_columns.includes(col.id);
            return (
              <label key={col.id} className={`feature-toggle ${included ? "is-on" : ""}`}>
                <input
                  type="checkbox"
                  checked={included}
                  onChange={() => onToggleFeature(col.id)}
                />
                <span>{col.name}</span>
                <span className="muted mono small">{col.role}</span>
              </label>
            );
          })}
        </div>
      </div>

      {proposal.preprocessing_summary && proposal.preprocessing_summary.length > 0 && (
        <details className="evidence">
          <summary>Leak-free preprocessing steps</summary>
          <ul className="muted small">
            {proposal.preprocessing_summary.map((item, index) => (
              <li key={index}>{item}</li>
            ))}
          </ul>
        </details>
      )}

      {proposal.auto_decisions.length > 0 && (
        <details className="evidence">
          <summary>Automatic decisions ({proposal.auto_decisions.length})</summary>
          <ul className="muted small">
            {proposal.auto_decisions.map((item, index) => (
              <li key={index}>{item}</li>
            ))}
          </ul>
        </details>
      )}
    </div>
  );
}

function RunReport({ bundle }: { bundle: TrainingBundle }) {
  const { run, model, evidence } = bundle;
  const best = run.test_metrics[run.primary_metric];
  const baseline = run.baseline_metrics[run.primary_metric];
  const improved =
    typeof best === "number" &&
    typeof baseline === "number" &&
    (run.higher_is_better ? best > baseline : best < baseline);

  return (
    <section className="panel result relative overflow-hidden">
      <PatternCraftSurface variant="dashed-top-fade" opacity={0.2} />
      <BorderBeam size={115} duration={9} />
      <div className="result__head relative z-10">
        <h2>
          {run.selected ?? "Training run"} — {run.target_name}
        </h2>
        <div className="row-wrap">
          <span className="chip chip--accent">{run.task}</span>
          {run.cv_test_gap != null && (
            <span className="chip" title="CV mean minus holdout test score">
              CV→test gap {formatValue(run.cv_test_gap)}
            </span>
          )}
          {run.calibration?.ece != null && (
            <span className="chip chip--ok" title="Expected calibration error">
              ECE {run.calibration.ece.toFixed(3)}
            </span>
          )}
          <a
            className="btn btn--ghost btn--small"
            href={api.trainingReportUrl(run.id, "md")}
            download={`prism-training-${run.id.slice(0, 8)}.md`}
          >
            Report .md
          </a>
          <a
            className="btn btn--ghost btn--small"
            href={api.trainingReportUrl(run.id, "json")}
            download={`prism-training-${run.id.slice(0, 8)}.json`}
          >
            Export .json
          </a>
        </div>
      </div>

      {run.explanation && <p className="explanation">{run.explanation}</p>}

      <div className="metric-grid relative z-10">
        <MetricCard
          label={`${metricLabel(run.primary_metric)} (holdout)`}
          rawValue={best}
          value={formatValue(best)}
          sub={`baseline ${formatValue(baseline)}`}
          better={improved}
          highlight
        />
        {Object.entries(run.test_metrics)
          .filter(([key]) => key !== run.primary_metric)
          .map(([key, value]) => (
            <MetricCard
              key={key}
              label={metricLabel(key)}
              rawValue={value}
              value={formatValue(value)}
              sub={`baseline ${formatValue(run.baseline_metrics[key])}`}
              better={null}
            />
          ))}
      </div>

      <h3 className="spacer-top">Cross-validation leaderboard</h3>
      <div className="table-wrap">
        <table className="grid">
          <thead>
            <tr>
              <th>Candidate</th>
              <th className="num">CV {metricLabel(run.primary_metric)}</th>
              <th className="num">CV σ</th>
              <th className="num">Fit (s)</th>
              <th>Notes</th>
            </tr>
          </thead>
          <tbody>
            {run.leaderboard.map((candidate) => (
              <CandidateRow key={candidate.name} candidate={candidate} />
            ))}
          </tbody>
        </table>
      </div>
      <p className="muted small">
        Ties are broken toward simpler models; the winner is scored on locked holdout exactly once.
      </p>

      {(run.roc_curve || run.pr_curve || run.calibration) && (
        <div className="chart-grid-2 spacer-top">
          {run.roc_curve && (
            <CurveChart
              title={`ROC curve (AUC ${run.roc_curve.auc?.toFixed(3) ?? "—"})`}
              xLabel="False positive rate"
              yLabel="True positive rate"
              curve={run.roc_curve}
              diagonal
            />
          )}
          {run.pr_curve && (
            <CurveChart
              title={`Precision–Recall curve (AP ${run.pr_curve.auc?.toFixed(3) ?? "—"})`}
              xLabel="Recall"
              yLabel="Precision"
              curve={run.pr_curve}
            />
          )}
          {run.calibration && run.calibration.x.length > 0 && (
            <CalibrationChart calibration={run.calibration} />
          )}
        </div>
      )}

      {run.residual_plot && run.residual_plot.length > 0 && (
        <div className="chart-grid-2 spacer-top">
          <RegressionPlot mode="actual_pred" points={run.residual_plot} />
          <RegressionPlot mode="residual" points={run.residual_plot} />
        </div>
      )}

      {run.importances.length > 0 && (
        <>
          <h3 className="spacer-top">Permutation feature importance (holdout)</h3>
          <ImportanceList run={run} />
          <p className="muted small">Predictive contribution, not causation.</p>
        </>
      )}

      {run.confusion && (
        <>
          <h3 className="spacer-top">Confusion matrix (holdout)</h3>
          <ConfusionMatrixView run={run} />
        </>
      )}

      {run.subgroup_metrics && run.subgroup_metrics.length > 0 && (
        <>
          <h3 className="spacer-top">
            Subgroup performance ({run.subgroup_column})
          </h3>
          <div className="table-wrap">
            <table className="grid">
              <thead>
                <tr>
                  <th>Subgroup</th>
                  <th className="num">Holdout n</th>
                  <th className="num">{metricLabel(run.primary_metric)}</th>
                  <th>Note</th>
                </tr>
              </thead>
              <tbody>
                {run.subgroup_metrics.map((sg) => (
                  <tr key={sg.group}>
                    <td>{sg.group}</td>
                    <td className="num">{sg.n.toLocaleString()}</td>
                    <td className="num">
                      {sg.metric_value === null ? "—" : formatValue(sg.metric_value)}
                    </td>
                    <td className="muted small">{sg.note ?? "evaluated"}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        </>
      )}

      <details className="evidence">
        <summary>Evidence &amp; provenance</summary>
        <dl className="kv-list">
          <div className="kv">
            <dt>Train run</dt>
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
          {run.split && (
            <>
              <div className="kv">
                <dt>Split</dt>
                <dd>
                  {run.split.strategy} · {run.split.train_rows.toLocaleString()} train /{" "}
                  {run.split.test_rows.toLocaleString()} test
                  {run.split.dropped_rows > 0
                    ? ` · ${run.split.dropped_rows.toLocaleString()} dropped`
                    : ""}
                </dd>
              </div>
              <div className="kv">
                <dt>Train / test hash</dt>
                <dd className="mono small">
                  {shortHash(run.split.train_hash)} / {shortHash(run.split.test_hash)}
                </dd>
              </div>
            </>
          )}
          {model && (
            <>
              <div className="kv">
                <dt>Registered model</dt>
                <dd className="mono">{model.id}</dd>
              </div>
              <div className="kv">
                <dt>Downloads</dt>
                <dd className="downloads">
                  <a href={api.modelDownloadUrl(model.id)} download={`${model.id}.joblib`}>
                    pipeline.joblib
                  </a>
                  {" · "}
                  <a href={api.modelCardUrl(model.id)} download={`${model.id}-card.json`}>
                    model_card.json
                  </a>
                </dd>
              </div>
            </>
          )}
          {evidence && (
            <div className="kv">
              <dt>Environment</dt>
              <dd className="mono small">
                {Object.entries(evidence.library_versions)
                  .map(([name, ver]) => `${name} ${ver}`)
                  .join(", ")}
              </dd>
            </div>
          )}
        </dl>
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

function CurveChart({
  title,
  xLabel,
  yLabel,
  curve,
  diagonal = false,
}: {
  title: string;
  xLabel: string;
  yLabel: string;
  curve: CurveData;
  diagonal?: boolean;
}) {
  const buildOption = useMemo(
    () =>
      (colors: import("../theme").ChartThemeColors): EChartsOption => {
        const pts = curve.x.map((x, i) => [x, curve.y[i] ?? 0]);
        return {
          color: [colors.accent, colors.muted],
          title: {
            text: title,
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
          grid: { left: 48, right: 20, top: 40, bottom: 40 },
          xAxis: {
            type: "value",
            min: 0,
            max: 1,
            name: xLabel,
            nameLocation: "middle",
            nameGap: 24,
            nameTextStyle: { color: colors.muted, fontSize: 11 },
            axisLabel: { color: colors.muted, fontSize: 11 },
            splitLine: { lineStyle: { color: colors.line } },
          },
          yAxis: {
            type: "value",
            min: 0,
            max: 1.02,
            name: yLabel,
            nameTextStyle: { color: colors.muted, fontSize: 11 },
            axisLabel: { color: colors.muted, fontSize: 11 },
            splitLine: { lineStyle: { color: colors.line } },
          },
          series: [
            {
              type: "line",
              data: pts,
              smooth: false,
              showSymbol: false,
              lineStyle: { width: 2.2, color: colors.accent },
              areaStyle: { color: colors.accent, opacity: 0.14 },
            },
            ...(diagonal
              ? [
                  {
                    type: "line" as const,
                    data: [
                      [0, 0],
                      [1, 1],
                    ],
                    showSymbol: false,
                    lineStyle: { type: "dashed" as const, width: 1.2, color: colors.muted },
                  },
                ]
              : []),
          ],
        };
      },
    [title, xLabel, yLabel, curve, diagonal],
  );
  return <EChartBox buildOption={buildOption} height={270} className="chart chart--compact" />;
}

function RegressionPlot({
  mode,
  points,
}: {
  mode: "actual_pred" | "residual";
  points: ResidualPoint[];
}) {
  const buildOption = useMemo(
    () =>
      (colors: import("../theme").ChartThemeColors): EChartsOption => {
        const data =
          mode === "actual_pred"
            ? points.map((p) => [p.actual, p.predicted])
            : points.map((p) => [p.predicted, p.residual]);
        const minVal = Math.min(...points.map((p) => Math.min(p.actual, p.predicted)));
        const maxVal = Math.max(...points.map((p) => Math.max(p.actual, p.predicted)));
        return {
          color: [colors.accent, colors.warn],
          title: {
            text: mode === "actual_pred" ? "Actual vs predicted" : "Residuals vs predicted",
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
          grid: { left: 56, right: 20, top: 40, bottom: 40 },
          xAxis: {
            type: "value",
            name: mode === "actual_pred" ? "Actual" : "Predicted",
            nameLocation: "middle",
            nameGap: 24,
            nameTextStyle: { color: colors.muted, fontSize: 11 },
            axisLabel: { color: colors.muted, fontSize: 11 },
            splitLine: { lineStyle: { color: colors.line } },
          },
          yAxis: {
            type: "value",
            name: mode === "actual_pred" ? "Predicted" : "Residual",
            nameTextStyle: { color: colors.muted, fontSize: 11 },
            axisLabel: { color: colors.muted, fontSize: 11 },
            splitLine: { lineStyle: { color: colors.line } },
          },
          series: [
            {
              type: "scatter",
              symbolSize: 7,
              itemStyle: { color: colors.accent, opacity: 0.8 },
              data,
            },
            mode === "actual_pred"
              ? {
                  type: "line",
                  showSymbol: false,
                  lineStyle: { type: "dashed", color: colors.muted },
                  data: [
                    [minVal, minVal],
                    [maxVal, maxVal],
                  ],
                }
              : {
                  type: "line",
                  showSymbol: false,
                  lineStyle: { type: "dashed", color: colors.muted },
                  data: [
                    [Math.min(...points.map((p) => p.predicted)), 0],
                    [Math.max(...points.map((p) => p.predicted)), 0],
                  ],
                },
          ],
        };
      },
    [mode, points],
  );
  return <EChartBox buildOption={buildOption} height={270} className="chart chart--compact" />;
}

function CalibrationChart({ calibration }: { calibration: CalibrationCurve }) {
  const buildOption = useMemo(
    () =>
      (colors: import("../theme").ChartThemeColors): EChartsOption => {
        const pts = calibration.x.map((x, idx) => [x, calibration.y[idx]]);
        return {
          color: [colors.ok, colors.muted],
          title: {
            text: `Calibration curve (ECE ${calibration.ece !== null ? calibration.ece.toFixed(3) : "—"})`,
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
          grid: { left: 48, right: 20, top: 40, bottom: 40 },
          xAxis: {
            type: "value",
            min: 0,
            max: 1,
            name: "Predicted probability",
            nameLocation: "middle",
            nameGap: 24,
            nameTextStyle: { color: colors.muted, fontSize: 11 },
            axisLabel: { color: colors.muted, fontSize: 11 },
            splitLine: { lineStyle: { color: colors.line } },
          },
          yAxis: {
            type: "value",
            min: 0,
            max: 1,
            name: "Observed positive",
            nameTextStyle: { color: colors.muted, fontSize: 11 },
            axisLabel: { color: colors.muted, fontSize: 11 },
            splitLine: { lineStyle: { color: colors.line } },
          },
          series: [
            {
              type: "line",
              data: pts,
              symbolSize: 7,
              lineStyle: { width: 2.2, color: colors.ok },
              itemStyle: { color: colors.ok },
            },
            {
              type: "line",
              data: [
                [0, 0],
                [1, 1],
              ],
              showSymbol: false,
              lineStyle: { type: "dashed", width: 1.2, color: colors.muted },
            },
          ],
        };
      },
    [calibration],
  );
  return <EChartBox buildOption={buildOption} height={270} className="chart chart--compact" />;
}

function MetricCard({
  label,
  value,
  rawValue,
  sub,
  better,
  highlight = false,
}: {
  label: string;
  value: string;
  rawValue?: number | null;
  sub: string;
  better: boolean | null;
  highlight?: boolean;
}) {
  const canTick =
    typeof rawValue === "number" &&
    Number.isFinite(rawValue) &&
    (rawValue === 0 || (Math.abs(rawValue) >= 0.01 && Math.abs(rawValue) < 1_000_000));
  const decimals = canTick
    ? Number.isInteger(rawValue)
      ? 0
      : Math.abs(rawValue) < 10
        ? 3
        : 2
    : 0;
  return (
    <div className="metric-card relative overflow-hidden">
      {highlight && better === true && <BorderBeam size={72} duration={7} />}
      <div className="metric-card__label">{label}</div>
      <div className="metric-card__value">
        {canTick ? <NumberTicker value={rawValue} decimalPlaces={decimals} /> : value}
      </div>
      <div className="metric-card__sub">
        {sub}
        {better === true && <span className="chip chip--ok">beats baseline</span>}
        {better === false && <span className="chip chip--warn">below baseline</span>}
      </div>
    </div>
  );
}

function CandidateRow({ candidate }: { candidate: CandidateResult }) {
  return (
    <tr className={candidate.selected ? "row--selected" : ""}>
      <td>
        {candidate.label}
        {candidate.selected && <span className="chip chip--ok">selected</span>}
      </td>
      <td className="num">{formatValue(candidate.cv_mean)}</td>
      <td className="num">{formatValue(candidate.cv_std)}</td>
      <td className="num">
        {candidate.fit_seconds === null ? "—" : candidate.fit_seconds.toFixed(2)}
      </td>
      <td className="muted small">{candidate.notes.join("; ") || "—"}</td>
    </tr>
  );
}

function ImportanceList({ run }: { run: TrainRun }) {
  const items = run.importances.slice(0, MAX_IMPORTANCES);
  const max = Math.max(...items.map((item) => Math.abs(item.importance)), 1e-9);
  return (
    <ul className="importance-list">
      {items.map((item) => (
        <li key={item.column} className="importance">
          <span className="importance__name">{item.name}</span>
          <span className="importance__bar-wrap" aria-hidden="true">
            <span
              className="importance__bar"
              style={{ width: `${Math.max((Math.abs(item.importance) / max) * 100, 2)}%` }}
            />
          </span>
          <span className="importance__value num">{item.importance.toFixed(4)}</span>
        </li>
      ))}
    </ul>
  );
}

function ConfusionMatrixView({ run }: { run: TrainRun }) {
  const confusion = run.confusion;
  if (!confusion) return null;
  const maxCell = Math.max(1, ...confusion.matrix.flat());
  return (
    <div className="table-wrap">
      <table className="grid confusion">
        <thead>
          <tr>
            <th>actual \ predicted</th>
            {confusion.labels.map((label) => (
              <th key={label} className="num">
                {label}
              </th>
            ))}
          </tr>
        </thead>
        <tbody>
          {confusion.matrix.map((row, rowIndex) => (
            <tr key={confusion.labels[rowIndex] ?? rowIndex}>
              <th>{confusion.labels[rowIndex] ?? rowIndex}</th>
              {row.map((value, colIndex) => {
                const intensity = Math.round((value / maxCell) * 28);
                return (
                  <td
                    key={colIndex}
                    className={rowIndex === colIndex ? "num diag" : "num"}
                    style={{
                      backgroundColor:
                        rowIndex === colIndex
                          ? `color-mix(in srgb, var(--ok) ${10 + intensity}%, transparent)`
                          : `color-mix(in srgb, var(--warn) ${Math.min(intensity, 22)}%, transparent)`,
                    }}
                  >
                    {value}
                  </td>
                );
              })}
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  );
}

function ModelRegistry({
  models,
  openModel,
  onToggle,
}: {
  models: ModelVersion[];
  openModel: string | null;
  onToggle: (id: string) => void;
}) {
  return (
    <section className="panel">
      <h2>Model registry</h2>
      <p className="muted small">
        Every trained model is registered with its input schema, model card, and live scorer.
      </p>
      {models.length === 0 ? (
        <p className="muted small">No models registered yet.</p>
      ) : (
        <ul className="model-list">
          {models.map((model) => (
            <li key={model.id} className="model-item">
              <button className="model-item__head" onClick={() => onToggle(model.id)}>
                <span className="model-item__name">
                  <span className="mono">{model.id}</span>
                  <span className="chip chip--accent">{model.task}</span>
                </span>
                <span className="muted small">
                  predicts <strong>{model.target_name}</strong> ·{" "}
                  {Object.entries(model.metrics)
                    .slice(0, 3)
                    .map(([key, value]) => `${metricLabel(key)} ${formatValue(value)}`)
                    .join(" · ")}
                </span>
              </button>
              {openModel === model.id && (
                <div className="model-detail">
                  <PredictTester model={model} />
                </div>
              )}
            </li>
          ))}
        </ul>
      )}
    </section>
  );
}
