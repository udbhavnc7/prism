import { MetricEvidence } from "./MetricEvidence";
import type { ReactNode } from "react";

import { formatValue, labelFor } from "../format";
import type { AnalysisPlan, DatasetVersion } from "../types";

interface Props {
  plan: AnalysisPlan;
  version: DatasetVersion | null;
}

function Row({ label, children }: { label: string; children: ReactNode }) {
  return (
    <div className="kv">
      <dt>{label}</dt>
      <dd>{children}</dd>
    </div>
  );
}

export default function PlanView({ plan, version }: Props) {
  const name = (column: string) => labelFor(column, version, plan);
  const cp = plan.comparison_period;

  return (
    <div className="plan">
      <div className="plan__head">
        <span className="chip chip--accent">{plan.operation}</span>
        {plan.time_grain && <span className="chip">{plan.time_grain}</span>}
        {plan.limit != null && <span className="chip">limit {plan.limit}</span>}
      </div>
      {plan.metric && <MetricEvidence metric={plan.metric} />}
      <dl className="kv-list">
        {plan.group_by.length > 0 && (
          <Row label="Group by">{plan.group_by.map(name).join(", ")}</Row>
        )}
        {plan.aggregations.length > 0 && (
          <Row label="Aggregations">
            {plan.aggregations
              .map((agg) => `${agg.func}(${name(agg.column)})`)
              .join(", ")}
          </Row>
        )}
        {cp && (
          <>
            <Row label="Compare across">{name(cp.temporal_column)}</Row>
            <Row label={cp.period_a.label ?? "Period A"}>
              {cp.period_a.start} → {cp.period_a.end}
            </Row>
            <Row label={cp.period_b.label ?? "Period B"}>
              {cp.period_b.start} → {cp.period_b.end}
            </Row>
          </>
        )}
        {plan.target_columns.length > 0 && (
          <Row label="Targets">{plan.target_columns.map(name).join(", ")}</Row>
        )}
        {plan.filters.length > 0 && (
          <Row label="Filters">
            {plan.filters
              .map((filter) => {
                const value =
                  filter.values ?? (filter.value === undefined ? null : filter.value);
                const shown = Array.isArray(value)
                  ? value.map(formatValue).join(", ")
                  : value === null
                    ? ""
                    : formatValue(value);
                return `${name(filter.column)} ${filter.op} ${shown}`.trim();
              })
              .join("; ")}
          </Row>
        )}
        {plan.sort.length > 0 && (
          <Row label="Sort">
            {plan.sort.map((s) => `${name(s.column)} ${s.direction}`).join(", ")}
          </Row>
        )}
      </dl>
    </div>
  );
}
