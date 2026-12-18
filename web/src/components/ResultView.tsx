import { MetricEvidence } from "./MetricEvidence";
import { useEffect, useState } from "react";

import ChartView from "./ChartView";
import PinToDashboard from "./PinToDashboard";
import { BorderBeam } from "./ui-kit/CraftworkMotion";
import { SmoothTabs } from "./ui-kit/KokonutUI";
import { KineticLink } from "./ui-kit/SkiperUI";
import { api } from "../api";
import { formatValue, labelFor, shortHash } from "../format";
import type { AnalysisBundle, AnalysisPlan, ChartSpec, DatasetVersion } from "../types";

const MAX_ROWS = 500;
const QUICK_CHARTS: ChartSpec["type"][] = ["bar", "line", "scatter", "histogram", "table"];

interface Props {
  bundle: AnalysisBundle;
  onReplay: (id: string) => void;
  version: DatasetVersion | null;
  onRefine?: (plan: AnalysisPlan) => void;
  onDrillFilter?: (columnId: string, value: string) => void;
  onPinned?: () => void;
}

export default function ResultView({
  bundle,
  version,
  onRefine,
  onDrillFilter,
  onPinned,
  onReplay,
}: Props) {
  const { analysis, result } = bundle;
  const [viewType, setViewType] = useState<ChartSpec["type"]>(analysis.chart?.type ?? "bar");
  const [chartInstance, setChartInstance] = useState<{
    getDataURL: (opts?: Record<string, unknown>) => string;
  } | null>(null);

  useEffect(() => {
    setViewType(analysis.chart?.type ?? "bar");
  }, [analysis.id, analysis.chart?.type]);

  if (!result) {
    return (
      <section className="panel">
        <p className="muted">No result artifact was produced for this analysis.</p>
      </section>
    );
  }

  const plan = analysis.plan;
  const baseChart = analysis.chart;
  const activeChart: ChartSpec | null = baseChart ? { ...baseChart, type: viewType } : null;
  const rows = result.rows.slice(0, MAX_ROWS);
  const header = (column: string) => {
    const unit = result.units?.[column];
    const label = labelFor(column, version, plan);
    return unit ? `${label} (${unit})` : label;
  };
  const warnings = [...new Set([...result.warnings, ...analysis.warnings])];

  const drillColumn = baseChart?.x ?? null;

  function handleDownloadPng() {
    if (!chartInstance) return;
    try {
      const url = chartInstance.getDataURL({ type: "png", pixelRatio: 2 });
      const a = document.createElement("a");
      a.href = url;
      a.download = `prism-chart-${analysis.id.slice(0, 8)}.png`;
      a.click();
    } catch {
      // Ignore canvas security issues in restricted modes.
    }
  }

  return (
    <section className="panel result relative overflow-hidden">
      <BorderBeam size={110} duration={12} />
      <div className="result__head">
        <div>
          <span className="eyebrow">Executed Result</span>
          <h2>{baseChart?.title ?? "Result"}</h2>
        </div>
        <div className="row-wrap">
          {result.truncated && (
            <span className="chip chip--warn">
              truncated to {result.row_count.toLocaleString()} rows
            </span>
          )}
          {baseChart && (
            <SmoothTabs
              ariaLabel="Chart view"
              compact
              value={viewType}
              onChange={(id) => setViewType(id as ChartSpec["type"])}
              items={QUICK_CHARTS.map((ct) => ({ id: ct, label: ct }))}
            />
          )}
        </div>
      </div>

      {plan?.metric && <MetricEvidence metric={plan.metric} />}
      <div className="result__pin">
        <div className="row-wrap items-center gap-2">
          <button className="btn btn--soft btn--small" onClick={() => onReplay(analysis.id)}>Replay &amp; compare</button>
          <PinToDashboard
            key={analysis.id}
            analysisId={analysis.id}
            defaultTitle={baseChart?.title ?? null}
            onPinned={onPinned}
          />
          {onRefine && plan && (
            <button type="button" className="btn btn--soft btn--small" onClick={() => onRefine(plan)}>
              Refine filters &amp; chart
            </button>
          )}
          {viewType !== "table" && chartInstance && (
            <button type="button" className="btn btn--ghost btn--small" onClick={handleDownloadPng}>
              Save PNG
            </button>
          )}
          <KineticLink
            href={api.analysisReportUrl(analysis.id, "md")}
            download={`prism-analysis-${analysis.id.slice(0, 8)}.md`}
            className="ml-1"
          >
            Report .md
          </KineticLink>
          <KineticLink
            href={api.analysisReportUrl(analysis.id, "json")}
            download={`prism-analysis-${analysis.id.slice(0, 8)}.json`}
            className="ml-2"
          >
            Export .json
          </KineticLink>
        </div>
      </div>

      {activeChart && viewType !== "table" && (
        <>
          <ChartView
            chart={activeChart}
            result={result}
            version={version}
            plan={plan}
            onChartReady={setChartInstance}
            onSelectCategory={
              drillColumn && onDrillFilter
                ? (label) => onDrillFilter(drillColumn, label)
                : undefined
            }
          />
          <p className="rationale">
            Why this chart: {baseChart?.rationale}
            {drillColumn && onDrillFilter ? " · Tip: click any bar or point to filter directly by that group." : ""}
          </p>
        </>
      )}

      {analysis.explanation && <p className="explanation">{analysis.explanation}</p>}

      <div className="table-wrap">
        <table className="grid">
          <thead>
            <tr>
              {result.columns.map((column) => (
                <th key={column}>{header(column)}</th>
              ))}
            </tr>
          </thead>
          <tbody>
            {rows.map((row, rowIndex) => (
              <tr key={rowIndex}>
                {result.columns.map((column, cellIndex) => (
                  <td
                    key={column}
                    className={typeof row[cellIndex] === "number" ? "num" : ""}
                  >
                    {formatValue(row[cellIndex])}
                  </td>
                ))}
              </tr>
            ))}
          </tbody>
        </table>
      </div>
      {result.rows.length > MAX_ROWS && (
        <p className="muted small">
          Showing the first {MAX_ROWS} of {result.row_count.toLocaleString()} rows.
        </p>
      )}

      <details className="evidence">
        <summary>Evidence &amp; provenance</summary>
        <dl className="kv-list">
          <div className="kv">
            <dt>Dataset version</dt>
            <dd className="mono break">{result.dataset_version}</dd>
          </div>
          <div className="kv">
            <dt>Dataset hash</dt>
            <dd className="mono">{shortHash(result.dataset_hash)}</dd>
          </div>
          <div className="kv">
            <dt>Plan hash</dt>
            <dd className="mono">{shortHash(result.plan_hash)}</dd>
          </div>
          <div className="kv">
            <dt>Rows returned</dt>
            <dd>
              {result.row_count.toLocaleString()}
              {result.truncated ? " (truncated)" : ""}
            </dd>
          </div>
          {result.filters_applied.length > 0 && (
            <div className="kv">
              <dt>Filters applied</dt>
              <dd>{result.filters_applied.join("; ")}</dd>
            </div>
          )}
        </dl>
        <pre className="sql">{result.sql}</pre>
      </details>

      {warnings.length > 0 && (
        <ul className="warnings">
          {warnings.map((warning, index) => (
            <li key={index}>{warning}</li>
          ))}
        </ul>
      )}
    </section>
  );
}
