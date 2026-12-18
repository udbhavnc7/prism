import { useEffect, useState } from "react";

import { api, ApiError } from "../api";
import ResultView from "./ResultView";
import { JobProgressBar, pollJob } from "./modes/shared";
import { BorderBeam } from "./ui-kit/CraftworkMotion";
import { AttractButton } from "./ui-kit/KokonutUI";
import { PatternCraftSurface } from "./ui-kit/PatternCraftSurface";
import type {
  AnalysisBundle,
  AnalysisPlan,
  DatasetVersion,
  PlanValidationResponse,
} from "../types";

function messageOf(error: unknown): string {
  if (error instanceof ApiError || error instanceof Error) return error.message;
  return String(error);
}

function templateFor(version: DatasetVersion): AnalysisPlan {
  const dimension =
    version.columns.find((column) => column.role === "dimension") ??
    version.columns.find((column) => column.role === "temporal") ??
    version.columns[0];
  const measure =
    version.columns.find((column) => column.role === "measure") ??
    version.columns.find(
      (column) => column.dtype === "integer" || column.dtype === "float",
    );

  return {
    dataset_version: version.id,
    operation: "aggregate",
    group_by: dimension ? [dimension.id] : [],
    time_grain: null,
    filters: [],
    aggregations: measure
      ? [{ column: measure.id, func: "sum", alias: null }]
      : dimension
        ? [{ column: dimension.id, func: "count", alias: null }]
        : [],
    target_columns: [],
    sort: [],
    limit: null,
    histogram_bins: null,
    comparison_period: null,
    chart_hint: "auto",
    description: "Expert plan",
  };
}

interface Props {
  onReplay: (id: string) => void;
  version: DatasetVersion | null;
}

export default function ExpertMode({ version, onReplay }: Props) {
  const [text, setText] = useState("");
  const [validation, setValidation] = useState<PlanValidationResponse | null>(null);
  const [bundle, setBundle] = useState<AnalysisBundle | null>(null);
  const [busy, setBusy] = useState(false);
  const [jobState, setJobState] = useState<string | null>(null);
  const [jobStage, setJobStage] = useState<string | null>(null);
  const [jobProgress, setJobProgress] = useState<number>(0);
  const [activeJobId, setActiveJobId] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    setValidation(null);
    setBundle(null);
    setJobState(null);
    setJobStage(null);
    setJobProgress(0);
    setError(null);
    setText(version ? JSON.stringify(templateFor(version), null, 2) : "");
  }, [version?.id]);

  function loadTemplate() {
    if (!version) return;
    setText(JSON.stringify(templateFor(version), null, 2));
    setValidation(null);
    setError(null);
  }

  function readPlan(): AnalysisPlan | null {
    try {
      const parsed: unknown = JSON.parse(text);
      if (!parsed || typeof parsed !== "object" || Array.isArray(parsed)) {
        throw new Error("The plan must be a JSON object.");
      }
      return parsed as AnalysisPlan;
    } catch (caught) {
      setError(`Plan JSON could not be parsed: ${messageOf(caught)}`);
      return null;
    }
  }

  async function handleValidate() {
    if (!version) return;
    const plan = readPlan();
    if (!plan) return;

    setBusy(true);
    setError(null);
    setBundle(null);
    try {
      setValidation(await api.validatePlan(version.id, plan));
    } catch (caught) {
      setError(messageOf(caught));
    } finally {
      setBusy(false);
    }
  }

  async function handleRun() {
    if (!version) return;
    const plan = readPlan();
    if (!plan) return;

    setBusy(true);
    setError(null);
    setBundle(null);
    setValidation(null);
    setJobState(null);
    try {
      const check = await api.validatePlan(version.id, plan);
      setValidation(check);
      if (!check.valid) {
        throw new Error("The plan has validation errors and was not executed.");
      }

      setJobState("QUEUED");
      const submission = await api.submit({
        dataset_version: version.id,
        plan,
        question: plan.description ?? "Expert plan",
      });
      if (
        submission.outcome !== "job" ||
        !submission.job_id ||
        !submission.analysis_id
      ) {
        throw new Error(submission.reason ?? "The plan was refused.");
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
          "plan execution",
        );
      } finally {
        setActiveJobId(null);
      }
      setBundle(await api.analysis(submission.analysis_id));
    } catch (caught) {
      setError(messageOf(caught));
    } finally {
      setBusy(false);
    }
  }

  return (
    <>
      <section className="panel ask">
        <h2>Expert mode</h2>
        <p className="muted small">
          Edit the typed AnalysisPlan directly. It is validated independently before
          execution, so an invalid plan is refused rather than run with different
          semantics.
        </p>

        {!version ? (
          <p className="muted small">Upload or select a dataset to edit a plan.</p>
        ) : (
          <>
            <div className="field-row">
              <div className="field">
                <span>Dataset version</span>
                <span className="mono small break">{version.id}</span>
              </div>
              <div className="field">
                <span>Starting point</span>
                <button className="btn btn--ghost btn--small" onClick={loadTemplate} disabled={busy}>
                  Reset from dataset
                </button>
              </div>
            </div>

            <label className="ask__label" htmlFor="plan-json">
              AnalysisPlan (JSON)
            </label>
            <textarea
              id="plan-json"
              className="plan-json"
              rows={24}
              value={text}
              disabled={busy}
              spellCheck={false}
              onChange={(event) => {
                setText(event.target.value);
                setValidation(null);
              }}
            />

            <div className="ask__actions">
              <button className="btn btn--soft" onClick={handleValidate} disabled={busy}>
                Validate plan
              </button>
              <AttractButton type="button" className="btn btn--primary" onClick={handleRun} disabled={busy}>
                {busy ? "Working…" : "▶ Run valid plan"}
              </AttractButton>
            </div>
            <JobProgressBar
              jobState={jobState}
              stage={jobStage}
              progress={jobProgress}
              jobId={activeJobId}
            />
          </>
        )}
      </section>

      {validation && (
        <section className="panel relative overflow-hidden">
          <PatternCraftSurface variant="dashed-top-fade" opacity={0.18} />
          {validation.valid && <BorderBeam size={95} duration={8} />}
          <div className="result__head relative z-10">
            <h3>Independent validation</h3>
            <span className={validation.valid ? "chip chip--ok" : "chip chip--err"}>
              {validation.valid ? "valid" : "invalid"}
            </span>
          </div>
          {validation.issues.length === 0 ? (
            <p className="muted small">No issues reported.</p>
          ) : (
            <ul className="issues">
              {validation.issues.map((issue, index) => (
                <li key={index} className={`issue issue--${issue.severity}`}>
                  <span
                    className={
                      issue.severity === "error"
                        ? "chip chip--err"
                        : "chip chip--warn"
                    }
                  >
                    {issue.severity}
                  </span>
                  <span className="mono small">{issue.code}</span>
                  <span>{issue.message}</span>
                  {issue.location && (
                    <span className="muted small">at {issue.location}</span>
                  )}
                </li>
              ))}
            </ul>
          )}
        </section>
      )}

      {error && (
        <section className="panel error">
          <strong>Error:</strong> {error}
        </section>
      )}

      {bundle && <ResultView onReplay={onReplay} bundle={bundle} version={version} />}
    </>
  );
}
