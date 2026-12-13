import type { MetricDefinition } from "../types";

export function metricFormula(metric: MetricDefinition) {
  const names = [metric.headers[metric.base_column]];
  for (const term of metric.adjustments) names.push(term.operation === "add" ? "+" : "−", metric.headers[term.column]);
  return "SUM(" + names.join(" ") + ")";
}

export function MetricEvidence({ metric }: { metric: MetricDefinition }) {
  return <details className="evidence metric-definition">
    <summary>{metric.name} · revision {metric.revision} · {metric.unit}</summary>
    <code>{metricFormula(metric)}</code>
    <p>Rows with a missing base value are excluded. Missing adjustments count as zero.</p>
    {metric.date_column && <p>Reporting date · {metric.headers[metric.date_column]}</p>}
  </details>;
}
