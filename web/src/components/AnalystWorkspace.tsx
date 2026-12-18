import { useEffect, useMemo, useState } from "react";

import { api, ApiError } from "../api";
import PlanView from "./PlanView";
import ResultView from "./ResultView";
import { BorderBeam } from "./ui-kit/CraftworkMotion";
import { AttractButton } from "./ui-kit/KokonutUI";
import { JobProgressBar, pollJob } from "./modes/shared";
import type {
  AnalysisBundle,
  AnalysisPlan,
  DatasetVersion,
  Filter,
  PlannerResult,
  ValidationIssue,
} from "../types";

const FILTER_OPS = [
  { value: "=", label: "=" },
  { value: "!=", label: "!=" },
  { value: ">", label: ">" },
  { value: ">=", label: ">=" },
  { value: "<", label: "<" },
  { value: "<=", label: "<=" },
  { value: "contains", label: "contains" },
  { value: "is_null", label: "is null" },
  { value: "not_null", label: "is not null" },
];

const AGG_FUNCS = ["sum", "mean", "median", "count", "min", "max", "count_distinct"];
const TIME_GRAINS = ["", "day", "week", "month", "quarter", "year"];
const CHART_HINTS = ["auto", "bar", "line", "scatter", "histogram", "table"];

function messageOf(error: unknown): string {
  if (error instanceof ApiError || error instanceof Error) return error.message;
  return String(error);
}

function buildStarterQuestions(version: DatasetVersion | null): string[] {
  if (!version) return [];
  const cols = version.columns;
  const measures = cols.filter((c) => c.role === "measure");
  const dims = cols.filter((c) => c.role === "dimension");
  const temporals = cols.filter((c) => c.role === "temporal");

  const hasRevenue = measures.some((c) => c.name.toLowerCase().includes("revenue"));
  const hasRegion = dims.some((c) => c.name.toLowerCase().includes("region"));
  const m1 = measures[0];
  const m2 = measures[1];
  const d1 = dims[0];
  const d2 = dims[1];
  const t1 = temporals[0];

  const out: string[] = [];
  if (hasRevenue && hasRegion && t1) {
    out.push("Which region contributed most to the October-to-November revenue decline?");
  }
  if (m1 && d1) {
    out.push(`Total ${m1.name} by ${d1.name}`);
  }
  if (m1 && t1) {
    out.push(`${m1.name} by ${t1.name} by month`);
  }
  if (m1 && (d2 ?? d1)) {
    const dim = d2 ?? d1;
    out.push(`Top 5 ${dim.name} by ${m1.name}`);
  }
  if (m1 && m2 && d1) {
    out.push(`Scatter plot of ${m1.name} vs ${m2.name} by ${d1.name}`);
  }
  if (out.length === 0 && d1) {
    out.push(`Count rows by ${d1.name}`);
  }
  return out.slice(0, 5);
}

function parseFilterValue(raw: string, columnDtype?: string): unknown {
  const trimmed = raw.trim();
  if (trimmed === "") return "";
  if (columnDtype === "integer" || columnDtype === "float") {
    const n = Number(trimmed);
    if (!Number.isNaN(n)) return n;
  }
  if (columnDtype === "boolean") {
    if (trimmed.toLowerCase() === "true") return true;
    if (trimmed.toLowerCase() === "false") return false;
  }
  return raw;
}

interface SessionEntry {
  question: string;
  bundle: AnalysisBundle;
}

interface Props {
  version: DatasetVersion | null;
  initialQuestion?: string | null;
  onReplay: (id: string) => void;
  onOpenMetrics: () => void;
  onOpenExpert?: () => void;
  onCompleted?: () => void;
  onPinned?: () => void;
  onToast?: (message: string, tone?: "ok" | "warn" | "err" | "info") => void;
}

export default function AnalystWorkspace({
  version,
  initialQuestion,
  onReplay,
  onOpenMetrics,
  onOpenExpert,
  onCompleted,
  onPinned,
  onToast,
}: Props) {
  const suggestions = useMemo(() => buildStarterQuestions(version), [version]);

  const [question, setQuestion] = useState(
    initialQuestion ||
      suggestions[0] ||
      "Which region contributed most to the October-to-November revenue decline?",
  );
  const [planner, setPlanner] = useState<PlannerResult | null>(null);
  const [bundle, setBundle] = useState<AnalysisBundle | null>(null);
  const [busy, setBusy] = useState(false);
  const [jobState, setJobState] = useState<string | null>(null);
  const [jobStage, setJobStage] = useState<string | null>(null);
  const [jobProgress, setJobProgress] = useState<number>(0);
  const [activeJobId, setActiveJobId] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);

  // Interactive plan/filter refiner state
  const [refineOpen, setRefineOpen] = useState(false);
  const [draftPlan, setDraftPlan] = useState<AnalysisPlan | null>(null);
  const [refineIssues, setRefineIssues] = useState<ValidationIssue[]>([]);
  const [history, setHistory] = useState<SessionEntry[]>([]);

  useEffect(() => {
    setPlanner(null);
    setBundle(null);
    setHistory([]);
    setError(null);
    setJobState(null);
    setJobStage(null);
    setJobProgress(0);
    setRefineOpen(false);
    setDraftPlan(null);
    setRefineIssues([]);
    if (initialQuestion) {
      setQuestion(initialQuestion);
    } else if (suggestions.length > 0) {
      setQuestion(suggestions[0]);
    }
  }, [version?.id, initialQuestion, suggestions]);

  function reset() {
    setPlanner(null);
    setBundle(null);
    setJobState(null);
    setJobStage(null);
    setJobProgress(0);
    setRefineOpen(false);
    setDraftPlan(null);
    setRefineIssues([]);
  }

  async function execute(plan: AnalysisPlan) {
    if (!version) return;
    setBundle(null);
    setJobState("QUEUED");
    setJobStage("submitting");
    setJobProgress(10);
    const submission = await api.submit({
      dataset_version: version.id,
      plan,
      question,
    });
    if (submission.outcome !== "job" || !submission.job_id || !submission.analysis_id) {
      throw new Error(submission.reason ?? "The question could not be executed.");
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
        "analysis",
      );
      const finishedBundle = await api.analysis(submission.analysis_id);
      setBundle(finishedBundle);
      setHistory((prev) => [
        { question: question || plan.description || "Executed plan", bundle: finishedBundle },
        ...prev.slice(0, 5),
      ]);
      onCompleted?.();
    } finally {
      setActiveJobId(null);
    }
  }

  async function runPreview(text: string) {
    if (!version) return;
    setError(null);
    setBusy(true);
    setBundle(null);
    setJobState(null);
    setRefineOpen(false);
    setRefineIssues([]);
    try {
      const res = await api.preview(version.id, text);
      setPlanner(res);
      if (res.plan) {
        setDraftPlan(structuredClone(res.plan));
      } else {
        setDraftPlan(null);
      }
    } catch (caught) {
      setError(messageOf(caught));
    } finally {
      setBusy(false);
    }
  }

  async function handleRun() {
    if (!version) return;
    setError(null);
    setBusy(true);
    setBundle(null);
    setJobState(null);
    try {
      let plan = planner?.plan ?? null;
      if (!plan) {
        const preview = await api.preview(version.id, question);
        setPlanner(preview);
        if (preview.outcome !== "plan" || !preview.plan) {
          if (preview.outcome === "clarify") {
            return;
          }
          throw new Error(
            preview.reason ?? preview.question ?? "Could not build a plan from that question.",
          );
        }
        plan = preview.plan;
        setDraftPlan(structuredClone(plan));
      }
      await execute(plan);
    } catch (caught) {
      setError(messageOf(caught));
    } finally {
      setBusy(false);
    }
  }

  function handleClarifyPick(opt: { label: string; column_id: string; kind: string }) {
    const options = planner?.clarify_options ?? [];
    let next = question;
    if (opt.kind === "measure" && options.length > 1) {
      // Strip competing measure names cleanly so the next preview unambiguously resolves.
      for (const other of options) {
        if (other.column_id !== opt.column_id) {
          const escaped = other.label.replace(/[.*+?^${}()|[\]\\]/g, "\\$&");
          next = next.replace(new RegExp(`\\b${escaped}\\b`, "gi"), " ");
        }
      }
      next = next
        .replace(/\b(vs|versus|and|or)\b\s*$/i, "")
        .replace(/\s{2,}/g, " ")
        .trim();
      if (!next.toLowerCase().includes(opt.label.toLowerCase())) {
        next = next ? `${opt.label}: ${next}` : `Total ${opt.label}`;
      }
    } else if (!next.toLowerCase().includes(opt.label.toLowerCase())) {
      next = `${next.trim()} by ${opt.label}`;
    }
    setQuestion(next);
    void runPreview(next);
  }

  function handleRefineFromResult(plan: AnalysisPlan) {
    const cloned = structuredClone(plan);
    setPlanner({
      outcome: "plan",
      plan: cloned,
      question: null,
      reason: null,
      matched_columns: [],
    });
    setDraftPlan(structuredClone(cloned));
    setRefineOpen(true);
    setRefineIssues([]);
    window.scrollTo({ top: 0, behavior: "smooth" });
  }

  async function handleDrillFilter(columnId: string, rawVal: string) {
    if (!version || !bundle?.analysis.plan) return;
    const plan = structuredClone(bundle.analysis.plan);
    const col = version.columns.find((c) => c.id === columnId || c.name === columnId);
    if (!col || col.role === "temporal") return;
    const typedVal = parseFilterValue(rawVal, col.dtype);
    const already = plan.filters.some(
      (f) => f.column === col.id && f.op === "=" && String(f.value) === String(typedVal),
    );
    if (already) return;
    plan.filters.push({ column: col.id, op: "=", value: typedVal });
    // Switch group_by to another dimension if currently grouping only on clicked dimension
    if (plan.group_by.length === 1 && plan.group_by[0] === col.id) {
      const altDim = version.columns.find((c) => c.role === "dimension" && c.id !== col.id);
      if (altDim) plan.group_by = [altDim.id];
    }
    setPlanner({
      outcome: "plan",
      plan,
      question: null,
      reason: null,
      matched_columns: [],
    });
    setDraftPlan(structuredClone(plan));
    setRefineOpen(true);
    setError(null);
    setBusy(true);
    try {
      const check = await api.validatePlan(version.id, plan);
      setRefineIssues(check.issues);
      if (check.valid) {
        onToast?.(`Drilled into ${col.name} = ${rawVal}`, "info");
        await execute(plan);
      }
    } catch (caught) {
      setError(messageOf(caught));
    } finally {
      setBusy(false);
    }
  }

  function updateDraft(mutator: (plan: AnalysisPlan) => void) {
    if (!draftPlan) return;
    const copy = structuredClone(draftPlan);
    mutator(copy);
    setDraftPlan(copy);
    setRefineIssues([]);
  }

  async function applyDraftPlan(andRun: boolean) {
    if (!version || !draftPlan) return;
    setError(null);
    setBusy(true);
    try {
      const check = await api.validatePlan(version.id, draftPlan);
      setRefineIssues(check.issues);
      if (!check.valid) {
        return;
      }
      setPlanner((prev) =>
        prev
          ? { ...prev, outcome: "plan", plan: draftPlan }
          : { outcome: "plan", plan: draftPlan, question: null, reason: null, matched_columns: [] },
      );
      if (andRun) {
        await execute(draftPlan);
      }
    } catch (caught) {
      setError(messageOf(caught));
    } finally {
      setBusy(false);
    }
  }

  const filterableColumns = version?.columns ?? [];
  const groupableColumns = version?.columns.filter((c) => c.role !== "identifier") ?? [];

  return (
    <>
      <section className="panel ask relative overflow-hidden">
        {(busy || Boolean(version)) && <BorderBeam size={115} duration={11} />}
        <div className="ask__top-row">
          <label className="ask__label" htmlFor="question">
            Ask an analytical question
          </label>
          <button className="btn btn--soft btn--small" onClick={onOpenMetrics}>Shared metrics</button>
          {onOpenExpert && version && (
            <button type="button" className="btn btn--ghost btn--small" onClick={onOpenExpert}>
              Expert JSON →
            </button>
          )}
        </div>

        <textarea
          id="question"
          rows={3}
          value={question}
          disabled={!version || busy}
          placeholder={
            version
              ? "e.g. Which region contributed most to the October-to-November revenue decline?"
              : "Load or upload a dataset from Workspace to begin."
          }
          onChange={(event) => {
            setQuestion(event.target.value);
            if (planner) setPlanner(null);
          }}
          onKeyDown={(event) => {
            if ((event.ctrlKey || event.metaKey) && event.key === "Enter" && version && !busy && question.trim()) {
              event.preventDefault();
              void handleRun();
            }
          }}
        />
        <div className="small muted" style={{ marginTop: 4 }}>
          Tip: Press <kbd className="kbd">Ctrl</kbd>+<kbd className="kbd">Enter</kbd> to run immediately.
        </div>

        {suggestions.length > 0 && (
          <div className="suggestion-row" aria-label="Suggested starter questions">
            <span className="muted small">Try:</span>
            {suggestions.map((s) => (
              <button
                key={s}
                type="button"
                className={`chip-btn ${question === s ? "is-active" : ""}`}
                disabled={busy}
                onClick={() => {
                  setQuestion(s);
                  void runPreview(s);
                }}
              >
                {s}
              </button>
            ))}
          </div>
        )}

        <div className="ask__actions">
          <button
            className="btn btn--soft"
            onClick={() => void runPreview(question)}
            disabled={!version || busy || !question.trim()}
          >
            Preview plan
          </button>
          <AttractButton
            onClick={handleRun}
            disabled={!version || busy || !question.trim()}
          >
            {busy ? "Working…" : "▶ Run analysis"}
          </AttractButton>
        </div>

        <JobProgressBar
          jobState={jobState}
          stage={jobStage}
          progress={jobProgress}
          jobId={activeJobId}
        />
      </section>

      {planner && planner.outcome !== "plan" && (
        <section className="panel notice">
          <h3>
            {planner.outcome === "clarify"
              ? "Clarification needed — pick one to continue"
              : "Cannot answer safely"}
          </h3>
          <p>
            {planner.reason ??
              planner.question ??
              "The question needs to be more specific before it can be answered."}
          </p>
          {planner.clarify_options && planner.clarify_options.length > 0 && (
            <div className="suggestion-row">
              {planner.clarify_options.map((opt) => (
                <button
                  key={`${opt.column_id}:${opt.label}`}
                  type="button"
                  className="btn btn--primary btn--small"
                  disabled={busy}
                  onClick={() => handleClarifyPick(opt)}
                >
                  Use {opt.label} ({opt.kind})
                </button>
              ))}
            </div>
          )}
        </section>
      )}

      {planner?.plan && (
        <section className="panel">
          <div className="result__head">
            <h3>
              Proposed plan{" "}
              <span className="muted">— validated deterministically before execution</span>
            </h3>
            <button
              type="button"
              className="btn btn--soft btn--small"
              onClick={() => {
                setRefineOpen((prev) => !prev);
                if (!draftPlan && planner.plan) setDraftPlan(structuredClone(planner.plan));
              }}
            >
              {refineOpen ? "Hide refiner" : "Refine plan & filters"}
            </button>
          </div>

          <PlanView plan={planner.plan} version={version} />

          {refineOpen && draftPlan && (
            <div className="refiner">
              <div className="refiner__grid">
                {draftPlan.aggregations.length > 0 && (
                  <div className="field">
                    <label>Aggregation</label>
                    <select
                      disabled={!!draftPlan.metric}
                      value={draftPlan.aggregations[0].func}
                      onChange={(e) =>
                        updateDraft((p) => {
                          p.aggregations[0].func = e.target.value;
                        })
                      }
                    >
                      {AGG_FUNCS.map((f) => (
                        <option key={f} value={f}>
                          {f}
                        </option>
                      ))}
                    </select>
                  </div>
                )}

                <div className="field">
                  <label>Group by</label>
                  <select
                    value={draftPlan.group_by[0] ?? ""}
                    onChange={(e) =>
                      updateDraft((p) => {
                        p.group_by = e.target.value ? [e.target.value] : [];
                      })
                    }
                  >
                    <option value="">(no grouping)</option>
                    {groupableColumns.map((c) => (
                      <option key={c.id} value={c.id}>
                        {c.name} ({c.role})
                      </option>
                    ))}
                  </select>
                </div>

                <div className="field">
                  <label>Time grain</label>
                  <select
                    value={draftPlan.time_grain ?? ""}
                    onChange={(e) =>
                      updateDraft((p) => {
                        p.time_grain = e.target.value || null;
                      })
                    }
                  >
                    {TIME_GRAINS.map((g) => (
                      <option key={g} value={g}>
                        {g || "(none)"}
                      </option>
                    ))}
                  </select>
                </div>

                <div className="field">
                  <label>Limit rows</label>
                  <input
                    type="number"
                    min={1}
                    max={500}
                    placeholder="auto"
                    value={draftPlan.limit ?? ""}
                    onChange={(e) =>
                      updateDraft((p) => {
                        const val = Number(e.target.value);
                        p.limit = e.target.value && val > 0 ? val : null;
                      })
                    }
                  />
                </div>

                <div className="field">
                  <label>Chart hint</label>
                  <select
                    value={draftPlan.chart_hint}
                    onChange={(e) =>
                      updateDraft((p) => {
                        p.chart_hint = e.target.value;
                      })
                    }
                  >
                    {CHART_HINTS.map((h) => (
                      <option key={h} value={h}>
                        {h}
                      </option>
                    ))}
                  </select>
                </div>
              </div>

              <div className="refiner__filters">
                <div className="row-between">
                  <span className="muted small">Filters ({draftPlan.filters.length})</span>
                  <button
                    type="button"
                    className="btn btn--small"
                    disabled={filterableColumns.length === 0}
                    onClick={() =>
                      updateDraft((p) => {
                        const col = filterableColumns[0];
                        const nextFilter: Filter = {
                          column: col.id,
                          op: "=",
                          value: col.sample_values[0] ?? "",
                        };
                        p.filters.push(nextFilter);
                      })
                    }
                  >
                    + Add filter
                  </button>
                </div>

                {draftPlan.filters.map((f, idx) => {
                  const col = filterableColumns.find((c) => c.id === f.column);
                  const noValue = f.op === "is_null" || f.op === "not_null";
                  const datalistId = `filter-vals-${idx}`;
                  return (
                    <div className="filter-row" key={idx}>
                      <select
                        value={f.column}
                        onChange={(e) =>
                          updateDraft((p) => {
                            p.filters[idx].column = e.target.value;
                          })
                        }
                      >
                        {filterableColumns.map((c) => (
                          <option key={c.id} value={c.id}>
                            {c.name}
                          </option>
                        ))}
                      </select>
                      <select
                        value={f.op}
                        onChange={(e) =>
                          updateDraft((p) => {
                            p.filters[idx].op = e.target.value;
                          })
                        }
                      >
                        {FILTER_OPS.map((op) => (
                          <option key={op.value} value={op.value}>
                            {op.label}
                          </option>
                        ))}
                      </select>
                      {!noValue && (
                        <>
                          <input
                            type="text"
                            list={datalistId}
                            value={f.value === undefined || f.value === null ? "" : String(f.value)}
                            placeholder="value"
                            onChange={(e) =>
                              updateDraft((p) => {
                                p.filters[idx].value = parseFilterValue(e.target.value, col?.dtype);
                              })
                            }
                          />
                          {col && col.sample_values.length > 0 && (
                            <datalist id={datalistId}>
                              {col.sample_values.slice(0, 12).map((sv, i) => (
                                <option key={i} value={String(sv)} />
                              ))}
                            </datalist>
                          )}
                        </>
                      )}
                      <button
                        type="button"
                        className="btn btn--danger btn--small"
                        onClick={() =>
                          updateDraft((p) => {
                            p.filters.splice(idx, 1);
                          })
                        }
                      >
                        Remove
                      </button>
                    </div>
                  );
                })}
              </div>

              {refineIssues.length > 0 && (
                <ul className="warnings">
                  {refineIssues.map((issue, i) => (
                    <li key={i}>
                      [{issue.severity}] {issue.message}
                    </li>
                  ))}
                </ul>
              )}

              <div className="ask__actions">
                <button
                  type="button"
                  className="btn btn--small"
                  disabled={busy}
                  onClick={() => void applyDraftPlan(false)}
                >
                  Validate &amp; apply
                </button>
                <button
                  type="button"
                  className="btn btn--primary btn--small"
                  disabled={busy}
                  onClick={() => void applyDraftPlan(true)}
                >
                  Apply &amp; run
                </button>
              </div>
            </div>
          )}

          <div className="ask__actions">
            <button className="btn btn--primary" onClick={handleRun} disabled={busy}>
              ▶ Execute plan
            </button>
            <button className="btn btn--ghost" onClick={reset} disabled={busy}>
              Clear
            </button>
          </div>
        </section>
      )}

      {error && (
        <section className="panel error">
          <strong>Error:</strong> {error}
        </section>
      )}

      {history.length > 1 && (
        <section className="panel session-history">
          <div className="row-wrap">
            <span className="muted small">Session thread:</span>
            {history.map((entry, idx) => (
              <button
                key={entry.bundle.analysis.id}
                type="button"
                className={`chip-btn ${bundle?.analysis.id === entry.bundle.analysis.id ? "is-active" : ""}`}
                onClick={() => {
                  setQuestion(entry.question);
                  setBundle(entry.bundle);
                  if (entry.bundle.analysis.plan) {
                    setPlanner({
                      outcome: "plan",
                      plan: entry.bundle.analysis.plan,
                      question: null,
                      reason: null,
                      matched_columns: [],
                    });
                    setDraftPlan(structuredClone(entry.bundle.analysis.plan));
                  }
                }}
              >
                #{history.length - idx} {entry.question.slice(0, 38)}
                {entry.question.length > 38 ? "…" : ""}
              </button>
            ))}
          </div>
        </section>
      )}

      {bundle && (
        <ResultView
          onReplay={onReplay}
          bundle={bundle}
          version={version}
          onRefine={handleRefineFromResult}
          onDrillFilter={(col, val) => void handleDrillFilter(col, val)}
          onPinned={() => {
            onToast?.("Pinned chart to dashboard.", "ok");
            onPinned?.();
          }}
        />
      )}
    </>
  );
}
