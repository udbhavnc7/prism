import { useEffect, useMemo, useState } from "react";
import type { EChartsOption } from "echarts";

import { api, ApiError } from "../api";
import { formatValue, shortHash } from "../format";
import EChartBox from "./EChartBox";
import { JobProgressBar, pollJob } from "./modes/shared";
import { BorderBeam, NumberTicker } from "./ui-kit/CraftworkMotion";
import { AttractButton } from "./ui-kit/KokonutUI";
import { NeatMeshBanner } from "./ui-kit/NeatMeshBanner";
import { PatternCraftSurface } from "./ui-kit/PatternCraftSurface";
import type { ChartThemeColors } from "../theme";
import type {
  BacktestFold,
  DatasetVersion,
  ForecastBundle,
  ForecastModel,
  ForecastPlan,
  ForecastProposal,
  ForecastRun,
  ModelScore,
  SeriesAgg,
} from "../types";

const GRAINS = ["day", "week", "month", "quarter", "year"];
const AGGS: SeriesAgg[] = ["sum", "mean", "median", "min", "max", "count"];
const HORIZONS = [3, 5, 10, 20];
const INTERVALS = [0.5, 0.8, 0.9, 0.95];
const NUMERIC = new Set(["integer", "float"]);
const MODEL_LABELS: Record<ForecastModel, string> = {
  naive: "Naive",
  mean: "Mean",
  drift: "Drift",
  linear_trend: "Linear trend",
  seasonal_naive: "Seasonal naive",
};
const ALL_MODELS = Object.keys(MODEL_LABELS) as ForecastModel[];

function messageOf(error: unknown): string {
  if (error instanceof ApiError || error instanceof Error) return error.message;
  return String(error);
}

interface Props {
  version: DatasetVersion | null;
}

export default function Forecast({ version }: Props) {
  const [measure, setMeasure] = useState("");
  const [temporal, setTemporal] = useState("");
  const [aggregation, setAggregation] = useState("");
  const [grain, setGrain] = useState("day");
  const [horizon, setHorizon] = useState(5);
  const [folds, setFolds] = useState(3);
  const [interval, setIntervalLevel] = useState(0.8);
  const [candidates, setCandidates] = useState<ForecastModel[]>([]);
  const [proposal, setProposal] = useState<ForecastProposal | null>(null);
  const [bundle, setBundle] = useState<ForecastBundle | null>(null);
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

  function toggleModel(model: ForecastModel) {
    setCandidates((current) =>
      current.includes(model) ? current.filter((m) => m !== model) : [...current, model],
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
        await api.previewForecast({
          dataset_version: version.id,
          temporal_column: temporal || null,
          measure_column: measure || null,
          aggregation: aggregation || null,
          time_grain: grain || null,
          horizon,
          backtest_folds: folds,
          interval_level: interval,
          candidates: candidates.length ? candidates : null,
        }),
      );
    } catch (caught) {
      setError(messageOf(caught));
    } finally {
      setBusy(false);
    }
  }

  async function handleRun(plan: ForecastPlan) {
    if (!version) return;
    setError(null);
    setBusy(true);
    setBundle(null);
    setJobState("QUEUED");
    try {
      const submission = await api.submitForecast({ dataset_version: version.id, plan });
      if (submission.outcome !== "job" || !submission.job_id || !submission.forecast_run_id) {
        throw new Error(
          submission.reason ?? submission.question ?? "The forecast request was refused.",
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
          "forecast",
        );
        setBundle(await api.forecast(submission.forecast_run_id));
      } finally {
        setActiveJobId(null);
      }
    } catch (caught) {
      setError(messageOf(caught));
    } finally {
      setBusy(false);
    }
  }

  const measures =
    version?.columns.filter((c) => NUMERIC.has(c.dtype) && c.role !== "identifier") ?? [];
  const temporals =
    version?.columns.filter((c) => c.dtype === "date" || c.dtype === "datetime") ?? [];

  return (
    <>
      <section className="panel ask">
        <label className="ask__label">Forecast a series</label>
        <div className="field-row">
          <label className="field">
            <span>Measure</span>
            <select
              value={measure}
              onChange={(event) => setMeasure(event.target.value)}
              disabled={!version || busy}
            >
              <option value="">Auto (a numeric column)</option>
              {measures.map((column) => (
                <option key={column.id} value={column.id}>
                  {column.name}
                </option>
              ))}
            </select>
          </label>
          <label className="field">
            <span>Over time by</span>
            <select
              value={temporal}
              onChange={(event) => setTemporal(event.target.value)}
              disabled={!version || busy}
            >
              <option value="">Auto (the date column)</option>
              {temporals.map((column) => (
                <option key={column.id} value={column.id}>
                  {column.name}
                </option>
              ))}
            </select>
          </label>
          <label className="field">
            <span>Period</span>
            <select
              value={grain}
              onChange={(event) => setGrain(event.target.value)}
              disabled={!version || busy}
            >
              {GRAINS.map((value) => (
                <option key={value} value={value}>
                  {value}
                </option>
              ))}
            </select>
          </label>
          <label className="field">
            <span>Aggregate</span>
            <select
              value={aggregation}
              onChange={(event) => setAggregation(event.target.value)}
              disabled={!version || busy}
            >
              <option value="">Auto</option>
              {AGGS.map((value) => (
                <option key={value} value={value}>
                  {value}
                </option>
              ))}
            </select>
          </label>
        </div>
        <div className="field-row">
          <label className="field">
            <span>Horizon (steps)</span>
            <select
              value={horizon}
              onChange={(event) => setHorizon(Number(event.target.value))}
              disabled={!version || busy}
            >
              {HORIZONS.map((value) => (
                <option key={value} value={value}>
                  {value}
                </option>
              ))}
            </select>
          </label>
          <label className="field">
            <span>Backtest folds</span>
            <select
              value={folds}
              onChange={(event) => setFolds(Number(event.target.value))}
              disabled={!version || busy}
            >
              {[2, 3, 4, 5].map((value) => (
                <option key={value} value={value}>
                  {value}
                </option>
              ))}
            </select>
          </label>
          <label className="field">
            <span>Interval</span>
            <select
              value={interval}
              onChange={(event) => setIntervalLevel(Number(event.target.value))}
              disabled={!version || busy}
            >
              {INTERVALS.map((value) => (
                <option key={value} value={value}>
                  {Math.round(value * 100)}%
                </option>
              ))}
            </select>
          </label>
        </div>
        <div className="chips">
          {ALL_MODELS.map((model) => (
            <button
              key={model}
              className={`chip-btn ${candidates.includes(model) ? "is-active" : ""}`}
              onClick={() => toggleModel(model)}
              disabled={!version || busy}
              type="button"
            >
              {MODEL_LABELS[model]}
            </button>
          ))}
        </div>
        <p className="muted small">
          PRISM aggregates the measure into one bounded series, scores each candidate with
          rolling-origin backtests that train only on earlier periods, and always compares the
          winner against the naive last-value baseline. No candidate is selected and nothing is
          forecast until you confirm. Leave the model chips empty to use the default family.
        </p>
        <div className="ask__actions">
          <button className="btn btn--soft" onClick={handlePreview} disabled={!version || busy}>
            Preview forecast plan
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
          <h3>{proposal.outcome === "clarify" ? "Clarification needed" : "No forecast"}</h3>
          <p>{proposal.reason ?? proposal.question ?? "Nothing to forecast in this dataset."}</p>
        </section>
      )}

      {proposal?.plan && (
        <section className="panel">
          <h3>
            Proposed forecast plan{" "}
            <span className="muted">— nothing has been executed yet</span>
          </h3>
          <ForecastPlanSummary plan={proposal.plan} version={version} />
          {proposal.auto_decisions.length > 0 && (
            <>
              <h3 className="spacer-top">Automatic choices</h3>
              <ul className="notes">
                {proposal.auto_decisions.map((note, index) => (
                  <li key={index}>{note}</li>
                ))}
              </ul>
            </>
          )}
          {proposal.withheld.length > 0 && (
            <>
              <h3 className="spacer-top">Kept out of the forecast</h3>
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
              onClick={() => handleRun(proposal.plan as ForecastPlan)}
              disabled={busy}
            >
              {busy ? "Forecasting…" : "Run this forecast"}
            </AttractButton>
          </div>
        </section>
      )}

      {error && (
        <section className="panel error">
          <strong>Error:</strong> {error}
        </section>
      )}

      {bundle?.run && <ForecastReport bundle={bundle} />}
    </>
  );
}

function ForecastPlanSummary({
  plan,
  version,
}: {
  plan: ForecastPlan;
  version: DatasetVersion | null;
}) {
  const nameOf = (id: string | null) =>
    id ? version?.columns.find((c) => c.id === id)?.name ?? id : "—";
  return (
    <dl className="kv-list">
      <div className="kv">
        <dt>Measure</dt>
        <dd>{nameOf(plan.measure_column)}</dd>
      </div>
      <div className="kv">
        <dt>Temporal column</dt>
        <dd>{nameOf(plan.temporal_column)}</dd>
      </div>
      <div className="kv">
        <dt>Grain / aggregation</dt>
        <dd>
          {plan.time_grain} · {plan.aggregation}
        </dd>
      </div>
      <div className="kv">
        <dt>Horizon</dt>
        <dd>{plan.horizon ?? "default"} steps</dd>
      </div>
      <div className="kv">
        <dt>Backtest folds</dt>
        <dd>{plan.backtest_folds ?? "default"}</dd>
      </div>
      <div className="kv">
        <dt>Prediction interval</dt>
        <dd>{plan.interval_level != null ? `${Math.round(plan.interval_level * 100)}%` : "default"}</dd>
      </div>
      <div className="kv">
        <dt>Candidate models</dt>
        <dd>{plan.candidates.join(", ") || "default family"}</dd>
      </div>
    </dl>
  );
}

function ForecastReport({ bundle }: { bundle: ForecastBundle }) {
  const { run, evidence } = bundle;
  const manifest = run.manifest;
  const selected = run.leaderboard.find((score) => score.selected) ?? null;

  return (
    <section className="panel result relative overflow-hidden">
      <NeatMeshBanner opacity={0.1} speed={1.2} />
      <PatternCraftSurface variant="dashed-top-fade" opacity={0.2} />
      <BorderBeam size={115} duration={9} />
      <div className="result__head relative z-10">
        <h2>Forecast</h2>
        {manifest && <span className="chip chip--accent">{manifest.time_grain} grain</span>}
        {manifest && <span className="chip">{manifest.series_length} periods</span>}
        {manifest?.backtest_folds ? (
          <span className="chip">{manifest.backtest_folds} backtest folds</span>
        ) : null}
        {manifest?.selected && <span className="chip chip--ok">{manifest.selected}</span>}
        {manifest?.interval_coverage != null && (
          <span className="chip">Coverage {(manifest.interval_coverage * 100).toFixed(0)}%</span>
        )}
      </div>

      {run.explanation && <p className="explanation">{run.explanation}</p>}

      {manifest && (
        <div className="metric-grid relative z-10">
          <Metric
            label="Selected model"
            value={manifest.selected ?? "none"}
            sub={selected ? `RMSE ${formatValue(selected.rmse)}` : ""}
          />
          <Metric
            label="Selected MAE"
            rawValue={manifest.selected_mae}
            value={formatValue(manifest.selected_mae)}
            sub={`${manifest.residual_count} residuals`}
            tone="good"
          />
          <Metric
            label="Naive baseline MAE"
            rawValue={manifest.baseline_mae}
            value={formatValue(manifest.baseline_mae)}
            sub="last-value benchmark"
          />
          <Metric
            label="Improvement"
            rawValue={manifest.improvement_pct}
            suffix="%"
            value={
              manifest.improvement_pct != null ? `${manifest.improvement_pct.toFixed(1)}%` : "—"
            }
            sub={selected?.mase != null ? `MASE ${formatValue(selected.mase)}` : "vs naive baseline"}
            tone={manifest.improvement_pct != null && manifest.improvement_pct > 0 ? "good" : "warn"}
          />
        </div>
      )}

      {run.history.length > 0 ? (
        <ForecastChart run={run} />
      ) : (
        <p className="muted">The series was empty, so there is nothing to plot.</p>
      )}

      {run.forecast.length === 0 && (
        <p className="muted">
          No forecast points were produced: the history was too short to hold out a backtest fold.
        </p>
      )}

      <h3 className="spacer-top">
        Model leaderboard <span className="muted">— ranked by out-of-sample MAE</span>
      </h3>
      <Leaderboard scores={run.leaderboard} />

      <h3 className="spacer-top">
        Chronological backtest <span className="muted">— each fold trains on earlier periods</span>
      </h3>
      <BacktestTable folds={run.backtest} />

      {manifest && manifest.assumptions.length > 0 && (
        <>
          <h3 className="spacer-top">Stated assumptions</h3>
          <ul className="notes">
            {manifest.assumptions.map((note, index) => (
              <li key={index}>{note}</li>
            ))}
          </ul>
        </>
      )}

      <details className="evidence">
        <summary>Evidence &amp; provenance</summary>
        <dl className="kv-list">
          <div className="kv">
            <dt>Forecast run</dt>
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
          {manifest && (
            <div className="kv">
              <dt>Series window</dt>
              <dd>
                {manifest.series_start ?? "—"} → {manifest.series_end ?? "—"}
              </dd>
            </div>
          )}
          {manifest && (
            <div className="kv">
              <dt>Interval basis</dt>
              <dd>
                {Math.round(manifest.interval_level * 100)}% · residual σ{" "}
                {formatValue(manifest.residual_std)}
              </dd>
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
                  .map(([name, libVersion]) => `${name} ${libVersion}`)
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

function Metric({
  label,
  value,
  rawValue,
  suffix = "",
  sub,
  tone,
}: {
  label: string;
  value: string;
  rawValue?: number | null;
  suffix?: string;
  sub: string;
  tone?: "good" | "warn";
}) {
  const className =
    tone === "good" ? "metric metric--good" : tone === "warn" ? "metric metric--warn" : "metric";
  const canTick =
    typeof rawValue === "number" &&
    Number.isFinite(rawValue) &&
    (rawValue === 0 || (Math.abs(rawValue) >= 0.01 && Math.abs(rawValue) < 1_000_000));
  const decimals = canTick ? (Number.isInteger(rawValue) ? 0 : 2) : 0;
  return (
    <div className={className}>
      <span className="metric__label">{label}</span>
      <span className="metric__value">
        {canTick ? <NumberTicker value={rawValue} decimalPlaces={decimals} suffix={suffix} /> : value}
      </span>
      <span className="metric__sub">{sub}</span>
    </div>
  );
}

function Leaderboard({ scores }: { scores: ModelScore[] }) {
  if (scores.length === 0) return <p className="muted">No candidate produced a finite score.</p>;
  return (
    <div className="table-wrap">
      <table className="grid">
        <thead>
          <tr>
            <th>Model</th>
            <th className="num">MAE</th>
            <th className="num">RMSE</th>
            <th className="num">MAPE %</th>
            <th className="num">MASE</th>
            <th className="num">Dir. Acc</th>
            <th className="num">Folds</th>
          </tr>
        </thead>
        <tbody>
          {scores.map((score) => (
            <tr key={score.model} className={score.selected ? "row--selected" : ""}>
              <td>
                {score.label}
                {score.selected && <span className="chip chip--ok">selected</span>}
              </td>
              <td className="num">{formatValue(score.mae)}</td>
              <td className="num">{formatValue(score.rmse)}</td>
              <td className="num">{formatValue(score.mape)}</td>
              <td className="num">{formatValue(score.mase)}</td>
              <td className="num">
                {score.directional_accuracy != null
                  ? `${(score.directional_accuracy * 100).toFixed(0)}%`
                  : "—"}
              </td>
              <td className="num">{formatValue(score.folds)}</td>
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  );
}

function BacktestTable({ folds }: { folds: BacktestFold[] }) {
  if (folds.length === 0) {
    return <p className="muted">The series was too short to hold out a backtest fold.</p>;
  }
  const models = Array.from(new Set(folds.flatMap((fold) => Object.keys(fold.mae))));
  return (
    <div className="table-wrap">
      <table className="grid">
        <thead>
          <tr>
            <th>Fold</th>
            <th className="num">Train</th>
            <th className="num">Test</th>
            <th>Train window</th>
            <th>Test window</th>
            {models.map((model) => (
              <th className="num" key={model}>
                {MODEL_LABELS[model as ForecastModel] ?? model}
              </th>
            ))}
          </tr>
        </thead>
        <tbody>
          {folds.map((fold) => (
            <tr key={fold.fold}>
              <td>{fold.fold}</td>
              <td className="num">{formatValue(fold.train_size)}</td>
              <td className="num">{formatValue(fold.test_size)}</td>
              <td className="mono small">
                {shortPeriod(fold.train_start)} → {shortPeriod(fold.train_end)}
              </td>
              <td className="mono small">
                {shortPeriod(fold.test_start)} → {shortPeriod(fold.test_end)}
              </td>
              {models.map((model) => (
                <td className="num" key={model}>
                  {formatValue(fold.mae[model])}
                </td>
              ))}
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  );
}

function shortPeriod(period: string | null): string {
  if (!period) return "—";
  return period.length > 10 ? period.slice(0, 10) : period;
}

function ForecastChart({ run }: { run: ForecastRun }) {
  const buildOption = useMemo(
    () => (colors: ChartThemeColors) => buildForecastOption(run, colors),
    [run],
  );
  return <EChartBox buildOption={buildOption} height={360} />;
}

function buildForecastOption(run: ForecastRun, colors: ChartThemeColors): EChartsOption {
  const history = run.history;
  const forecast = run.forecast;
  const categories = [
    ...history.map((point) => shortPeriod(point.period)),
    ...forecast.map((point) => (point.period ? shortPeriod(point.period) : `+${point.step}`)),
  ];
  const start = history.length;
  const actual: (number | null)[] = [
    ...history.map((point) => point.value),
    ...forecast.map(() => null),
  ];
  const projected: (number | null)[] = new Array(categories.length).fill(null);
  const lower: (number | null)[] = new Array(categories.length).fill(null);
  const upper: (number | null)[] = new Array(categories.length).fill(null);
  if (start > 0) projected[start - 1] = history[start - 1].value;
  forecast.forEach((point, index) => {
    const at = start + index;
    projected[at] = point.forecast;
    lower[at] = point.lower;
    upper[at] = point.upper;
  });
  const bandColor = colors.palette[2] ?? colors.warn;
  const band = {
    type: "line" as const,
    symbol: "none",
    itemStyle: { color: bandColor },
    lineStyle: { type: "dashed" as const, width: 1, opacity: 0.7 },
  };
  return {
    color: [colors.accent, colors.ok],
    tooltip: {
      trigger: "axis",
      backgroundColor: colors.panelRaised,
      borderColor: colors.line,
      textStyle: { color: colors.ink, fontSize: 12 },
    },
    legend: { data: ["Actual", "Forecast"], textStyle: { color: colors.muted } },
    grid: { left: 64, right: 24, top: 44, bottom: 56 },
    xAxis: {
      type: "category",
      data: categories,
      boundaryGap: false,
      axisLabel: { color: colors.muted },
      axisLine: { lineStyle: { color: colors.line } },
    },
    yAxis: {
      type: "value",
      axisLabel: { color: colors.muted },
      splitLine: { lineStyle: { color: colors.line } },
    },
    series: [
      {
        name: "Actual",
        type: "line",
        data: actual,
        symbol: "none",
        connectNulls: false,
        lineStyle: { width: 2.5, color: colors.accent },
        itemStyle: { color: colors.accent },
        areaStyle: { color: colors.accent, opacity: 0.08 },
      },
      {
        name: "Forecast",
        type: "line",
        data: projected,
        symbol: "circle",
        symbolSize: 6,
        lineStyle: { type: "dashed", width: 2.2, color: colors.ok },
        itemStyle: { color: colors.ok },
      },
      { ...band, name: "upper", data: upper },
      { ...band, name: "lower", data: lower },
    ],
  };
}
