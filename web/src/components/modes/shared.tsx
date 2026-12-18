import type { ReactNode } from "react";

import { api, ApiError } from "../../api";
import { AILoadingState, type AgentStep } from "../ui-kit/KokonutUI";
import { shortHash } from "../../format";
import type { JobInfo } from "../../types";

/** Shared pieces for the bounded preview -> confirm -> execute modes. */

export const TERMINAL_STATES = new Set(["SUCCEEDED", "FAILED", "CANCELLED"]);

export function messageOf(error: unknown): string {
  if (error instanceof ApiError || error instanceof Error) return error.message;
  return String(error);
}

export interface JobProgressUpdate {
  state: string;
  stage?: string | null;
  progress?: number;
}

export async function pollJob(
  jobId: string,
  onState: (state: string, meta?: JobProgressUpdate) => void,
  noun: string,
  timeoutMs = 180_000,
): Promise<JobInfo> {
  // Prefer Server-Sent Events (SSE) when EventSource is available, with automatic
  // fallback to bounded HTTP polling if the stream drops before terminal state.
  if (typeof EventSource !== "undefined") {
    const sseResult = await new Promise<JobInfo | null>((resolve) => {
      let settled = false;
      const es = new EventSource(api.jobEventsUrl(jobId));
      const timer = window.setTimeout(() => {
        if (!settled) {
          settled = true;
          es.close();
          resolve(null);
        }
      }, timeoutMs);

      es.addEventListener("job", (event) => {
        try {
          const job = JSON.parse((event as MessageEvent).data) as JobInfo;
          onState(job.state, {
            state: job.state,
            stage: job.stage ?? null,
            progress: job.progress ?? (job.state === "SUCCEEDED" ? 100 : 25),
          });
          if (TERMINAL_STATES.has(job.state) && !settled) {
            settled = true;
            window.clearTimeout(timer);
            es.close();
            resolve(job);
          }
        } catch {
          // ignore malformed chunk
        }
      });

      es.onerror = () => {
        if (!settled) {
          settled = true;
          window.clearTimeout(timer);
          es.close();
          resolve(null);
        }
      };
    });

    if (sseResult) {
      if (sseResult.state !== "SUCCEEDED") {
        throw new Error(sseResult.error ?? `The ${noun} ended in state ${sseResult.state}.`);
      }
      return sseResult;
    }
  }

  const deadline = Date.now() + timeoutMs;
  for (;;) {
    const payload = await api.job(jobId);
    onState(payload.job.state, {
      state: payload.job.state,
      stage: payload.job.stage ?? null,
      progress: payload.job.progress ?? (payload.job.state === "SUCCEEDED" ? 100 : 50),
    });
    if (TERMINAL_STATES.has(payload.job.state)) {
      if (payload.job.state !== "SUCCEEDED") {
        throw new Error(payload.job.error ?? `The ${noun} ended in state ${payload.job.state}.`);
      }
      return payload.job;
    }
    if (Date.now() > deadline) throw new Error(`Timed out waiting for the ${noun} to finish.`);
    await new Promise((resolve) => setTimeout(resolve, 350));
  }
}

export function stateChipClass(state: string | null): string {
  return state === "SUCCEEDED"
    ? "chip chip--ok"
    : state === "FAILED" || state === "CANCELLED"
      ? "chip chip--err"
      : "chip chip--accent";
}

export function JobProgressBar({
  jobState,
  stage,
  progress,
  jobId,
}: {
  jobState: string | null;
  stage?: string | null;
  progress?: number;
  jobId?: string | null;
}) {
  if (!jobState) return null;
  const pct =
    jobState === "SUCCEEDED"
      ? 100
      : typeof progress === "number" && progress > 0
        ? progress
        : jobState === "RUNNING"
          ? 55
          : 15;
  const active = !TERMINAL_STATES.has(jobState);
  const failed = jobState === "FAILED" || jobState === "CANCELLED";
  const done = jobState === "SUCCEEDED";
  const steps: AgentStep[] = [
    {
      id: "queue",
      label: "Dispatch bounded job",
      status: jobState === "QUEUED" ? "running" : "done",
      detail: jobId ? shortHash(jobId) : undefined,
    },
    {
      id: "exec",
      label: "Execute over immutable snapshot",
      status: failed
        ? "error"
        : done
          ? "done"
          : jobState === "RUNNING"
            ? "running"
            : "pending",
      detail: stage ? stage.replace(/_/g, " ") : undefined,
    },
    {
      id: "artifact",
      label: "Verify & register artifact",
      status: failed ? "error" : done ? "done" : "pending",
      detail: `${pct}%`,
    },
  ];
  return (
    <div className="job-progress">
      <div className="job-progress__meta">
        <span className={stateChipClass(jobState)}>{jobState}</span>
        {stage && <span className="muted small mono">{stage.replace(/_/g, " ")}</span>}
        <span className="muted small mono">{pct}%</span>
        {active && jobId && (
          <button
            type="button"
            className="btn btn--small"
            onClick={() => void api.cancelJob(jobId).catch(() => {})}
          >
            Cancel job
          </button>
        )}
      </div>
      <div className="job-progress__track" role="progressbar" aria-valuenow={pct} aria-valuemin={0} aria-valuemax={100}>
        <div
          className={`job-progress__fill ${
            jobState === "FAILED" || jobState === "CANCELLED"
              ? "job-progress__fill--err"
              : jobState === "SUCCEEDED"
                ? "job-progress__fill--ok"
                : ""
          }`}
          style={{ width: `${pct}%` }}
        />
      </div>
      <AILoadingState steps={steps} />
    </div>
  );
}

export function Refusal({
  outcome,
  reason,
  question,
  noun,
}: {
  outcome: string;
  reason: string | null;
  question: string | null;
  noun: string;
}) {
  return (
    <section className="panel notice">
      <h3>{outcome === "clarify" ? "Clarification needed" : `No ${noun}`}</h3>
      <p>{reason ?? question ?? `Nothing to ${noun} in this dataset.`}</p>
    </section>
  );
}

export function ProposalNotes({
  auto_decisions,
  withheld,
}: {
  auto_decisions: string[];
  withheld: string[];
}) {
  if (auto_decisions.length === 0 && withheld.length === 0) return null;
  return (
    <>
      {auto_decisions.length > 0 && (
        <>
          <h3 className="spacer-top">Automatic choices</h3>
          <ul className="notes">
            {auto_decisions.map((note, index) => (
              <li key={index}>{note}</li>
            ))}
          </ul>
        </>
      )}
      {withheld.length > 0 && (
        <>
          <h3 className="spacer-top">Kept out of the run</h3>
          <ul className="notes">
            {withheld.map((note, index) => (
              <li key={index}>{note}</li>
            ))}
          </ul>
        </>
      )}
    </>
  );
}

export function Metric({
  label,
  value,
  sub,
  tone,
}: {
  label: string;
  value: string;
  sub?: string;
  tone?: "good" | "warn";
}) {
  const className =
    tone === "good" ? "metric metric--good" : tone === "warn" ? "metric metric--warn" : "metric";
  return (
    <div className={className}>
      <span className="metric__label">{label}</span>
      <span className="metric__value">{value}</span>
      {sub && <span className="metric__sub">{sub}</span>}
    </div>
  );
}

export function NoteList({ title, notes }: { title: string; notes: string[] }) {
  if (notes.length === 0) return null;
  return (
    <>
      <h3 className="spacer-top">{title}</h3>
      <ul className="notes">
        {notes.map((note, index) => (
          <li key={index}>{note}</li>
        ))}
      </ul>
    </>
  );
}

export function Warnings({ warnings }: { warnings: string[] }) {
  if (warnings.length === 0) return null;
  return (
    <ul className="warnings">
      {warnings.map((warning, index) => (
        <li key={index}>{warning}</li>
      ))}
    </ul>
  );
}

export function Evidence({
  label,
  id,
  versions,
  datasetHash,
  planHash,
  queries,
  extra,
}: {
  label: string;
  id: string;
  versions?: { label: string; value: string }[];
  datasetHash?: string | null;
  planHash?: string | null;
  queries?: string[];
  extra?: ReactNode;
}) {
  return (
    <details className="evidence">
      <summary>Evidence &amp; provenance</summary>
      <dl className="kv-list">
        <div className="kv">
          <dt>{label}</dt>
          <dd className="mono break">{id}</dd>
        </div>
        {versions?.map((entry) => (
          <div className="kv" key={entry.label}>
            <dt>{entry.label}</dt>
            <dd className="mono break">{entry.value}</dd>
          </div>
        ))}
        {datasetHash && (
          <div className="kv">
            <dt>Dataset hash</dt>
            <dd className="mono">{shortHash(datasetHash)}</dd>
          </div>
        )}
        {planHash && (
          <div className="kv">
            <dt>Plan hash</dt>
            <dd className="mono">{shortHash(planHash)}</dd>
          </div>
        )}
        {queries && (
          <div className="kv">
            <dt>Queries executed</dt>
            <dd>{queries.length}</dd>
          </div>
        )}
        {extra}
      </dl>
      {queries && queries.length > 0 && (
        <details className="evidence">
          <summary>Parameterized SQL ({queries.length})</summary>
          {queries.map((sql, index) => (
            <pre className="sql" key={index}>
              {sql}
            </pre>
          ))}
        </details>
      )}
    </details>
  );
}

export function RunHistory({
  runs,
  onOpen,
  label,
}: {
  runs: { id: string; created_at: string }[];
  onOpen: (id: string) => void;
  label: string;
}) {
  if (runs.length === 0) return null;
  return (
    <section className="panel">
      <h3>Recent {label} runs</h3>
      <ul className="run-list">
        {runs.map((run) => (
          <li key={run.id}>
            <button className="link-button mono small break" onClick={() => onOpen(run.id)}>
              {run.id}
            </button>
            <span className="muted small">{run.created_at.slice(0, 19).replace("T", " ")}</span>
          </li>
        ))}
      </ul>
    </section>
  );
}
