import type { AnalysisPlan, DatasetVersion } from "./types";

// Longest first so "count_distinct_x" is read as count_distinct, not count.
const FUNCS = [
  "count_distinct",
  "stddev",
  "median",
  "mean",
  "count",
  "sum",
  "min",
  "max",
];

/**
 * Turn an output column key into a human label.
 *
 * Plans and artifacts address columns by id and use synthetic names such as
 * `sum_revenue_delta`. The UI should read like the source data, so ids resolve
 * to the profiled column name and derived/aggregated names are spelled out.
 */
export function labelFor(
  column: string,
  version: DatasetVersion | null,
  plan: AnalysisPlan | null,
): string {
  if (plan?.metric && (column === plan.metric.id || column === "sum_" + plan.metric.id)) return plan.metric.name;
  const known = version?.columns.find((c) => c.id === column);
  if (known) return known.name;

  if (column.endsWith("_share_of_delta")) {
    const base = column.slice(0, -"_share_of_delta".length);
    return `share of change · ${labelFor(base, version, plan)}`;
  }
  if (column.endsWith("_pct_change")) {
    const base = column.slice(0, -"_pct_change".length);
    return `Δ% ${labelFor(base, version, plan)}`;
  }
  if (column.endsWith("_delta")) {
    const base = column.slice(0, -"_delta".length);
    return `Δ ${labelFor(base, version, plan)}`;
  }
  if (column.endsWith("_a") || column.endsWith("_b")) {
    const isA = column.endsWith("_a");
    const base = column.slice(0, -2);
    const cp = plan?.comparison_period ?? null;
    const label = isA
      ? (cp?.period_a?.label ?? "period A")
      : (cp?.period_b?.label ?? "period B");
    return `${labelFor(base, version, plan)} · ${label}`;
  }
  for (const func of FUNCS) {
    if (column.startsWith(`${func}_`)) {
      return `${func}(${labelFor(column.slice(func.length + 1), version, plan)})`;
    }
  }
  return column;
}

export function formatValue(value: unknown): string {
  if (value === null || value === undefined) return "—";
  if (typeof value === "number") {
    if (!Number.isFinite(value)) return String(value);
    const magnitude = Math.abs(value);
    if (magnitude !== 0 && (magnitude < 0.01 || magnitude >= 1_000_000)) {
      return value.toExponential(2);
    }
    return value.toLocaleString(undefined, { maximumFractionDigits: 4 });
  }
  if (typeof value === "boolean") return value ? "true" : "false";
  return String(value);
}

export function shortHash(hash: string | undefined | null): string {
  if (!hash) return "—";
  return hash.length > 16 ? `${hash.slice(0, 16)}…` : hash;
}

const METRIC_LABELS: Record<string, string> = {
  f1_macro: "F1 (macro)",
  accuracy: "Accuracy",
  precision_macro: "Precision (macro)",
  recall_macro: "Recall (macro)",
  balanced_accuracy: "Balanced accuracy",
  roc_auc: "ROC AUC",
  pr_auc: "PR AUC",
  log_loss: "Log loss",
  brier_score: "Brier score",
  r2: "R²",
  rmse: "RMSE",
  mae: "MAE",
  median_ae: "Median AE",
  explained_variance: "Explained variance",
  mape: "MAPE",
};

/** Friendly label for a metric key; unknown keys are de-snake_cased. */
export function metricLabel(key: string): string {
  return METRIC_LABELS[key] ?? key.replace(/_/g, " ");
}

export function formatBytes(bytes: number): string {
  if (!Number.isFinite(bytes)) return "—";
  const units = ["B", "KB", "MB", "GB"];
  let value = bytes;
  let unit = 0;
  while (value >= 1024 && unit < units.length - 1) {
    value /= 1024;
    unit += 1;
  }
  return `${value.toFixed(unit === 0 ? 0 : 1)} ${units[unit]}`;
}
