"""Workspace metric definitions. All formula operands are typed column references."""

import re
from typing import Any

from pydantic import BaseModel, Field

from .config import Settings
from .errors import PlanValidationError
from .planner import DEFAULT_PLANNER
from .profile import slugify
from .schemas import (
    Aggregation, AnalysisPlan, ColumnRole, DatasetVersion, Filter,
    MetricAdjustment, MetricDefinition, MetricKind, MetricText,
    PlannerOutcome, PlannerResult, TimeGrain, ValidationIssue,
)


class MetricDraft(BaseModel):
    dataset_version: str
    name: MetricText
    unit: MetricText
    kind: MetricKind = "additive"
    base_column: str
    adjustments: list[MetricAdjustment] = Field(default_factory=list, max_length=12)
    denominator_column: str | None = None
    denominator_adjustments: list[MetricAdjustment] = Field(default_factory=list, max_length=12)
    scale: float = Field(default=1.0, gt=0.0, le=1_000_000.0)
    date_column: str | None = None


def required_columns(metric) -> list[str]:
    ordered = [
        metric.base_column,
        *(a.column for a in metric.adjustments),
        *([metric.denominator_column] if getattr(metric, "denominator_column", None) else []),
        *(a.column for a in getattr(metric, "denominator_adjustments", [])),
        *([metric.date_column] if metric.date_column else []),
    ]
    return list(dict.fromkeys(ordered))


def binding_issues(metric: MetricDefinition, dv: DatasetVersion) -> list[ValidationIssue]:
    messages = []
    if dv.column(metric.id):
        messages.append(f"A dataset column uses the reserved metric ID '{metric.id}'.")
    if metric.kind == "ratio" and not metric.denominator_column:
        messages.append("Ratio metrics require a denominator column.")
    for cid in required_columns(metric):
        column = dv.column(cid)
        if column is None or column.name != metric.headers.get(cid):
            messages.append(f"Missing expected column '{metric.headers.get(cid, cid)}' ({cid}).")
        elif cid == metric.date_column and not column.is_temporal:
            messages.append(f"Reporting date '{column.name}' must be a date or timestamp.")
        elif cid != metric.date_column and not column.is_numeric:
            messages.append(f"Formula input '{column.name}' must be numeric.")
    return [ValidationIssue(severity="error", code="METRIC_BINDING", message=m) for m in messages]


def define_metric(draft: MetricDraft, dv: DatasetVersion, revision: int) -> MetricDefinition:
    if not re.search(r"[A-Za-z0-9]", draft.name):
        raise PlanValidationError("Include a letter or number in the metric name.")
    if draft.kind == "ratio":
        if not draft.denominator_column:
            raise PlanValidationError("Ratio metrics require a denominator column.")
    elif draft.denominator_column or draft.denominator_adjustments:
        raise PlanValidationError("Denominator inputs are only valid for ratio metrics.")

    num_cols = [draft.base_column, *(a.column for a in draft.adjustments)]
    if len(num_cols) != len(set(num_cols)):
        raise PlanValidationError("Choose a different column for each numerator input.")
    den_cols = (
        [draft.denominator_column, *(a.column for a in draft.denominator_adjustments)]
        if draft.kind == "ratio" and draft.denominator_column
        else []
    )
    if len(den_cols) != len(set(den_cols)):
        raise PlanValidationError("Choose a different column for each denominator input.")
    if draft.date_column and draft.date_column in {*num_cols, *den_cols}:
        raise PlanValidationError("Choose a reporting date separate from formula inputs.")

    cols = required_columns(draft)
    definition = MetricDefinition(
        **draft.model_dump(exclude={"dataset_version"}), id="metric_" + slugify(draft.name),
        revision=revision, headers={c.id: c.name for c in dv.columns if c.id in cols},
    )
    issues = binding_issues(definition, dv)
    if issues:
        raise PlanValidationError(" ".join(i.message for i in issues), issues)
    return definition


def plan_metric_question(question: str, dv: DatasetVersion, metrics: list[MetricDefinition]) -> PlannerResult | None:
    # Prefer the longest named phrase at each position ("net revenue" before "revenue").
    if not metrics:
        return None
    def words(text):
        return " ".join(re.findall(r"[^\W_]+", text.casefold()))
    text = words(question)
    names = {words(m.name): m for m in metrics}
    pattern = r"\b(?:" + "|".join(re.escape(n) for n in sorted(names, key=len, reverse=True)) + r")\b"
    matches = list(dict.fromkeys(re.findall(pattern, text)))
    if not matches:
        return None
    if len(matches) != 1:
        return PlannerResult(outcome=PlannerOutcome.CLARIFY, question="Which shared metric should this analysis use?")
    metric = names[matches[0]]
    issues = binding_issues(metric, dv)
    if issues:
        return PlannerResult(outcome=PlannerOutcome.ABSTAIN, reason=" ".join(i.message for i in issues))

    expected_func = metric.expected_aggregation()
    rest = re.sub(pattern, "", text).strip()
    if all(word in {"the", "total", "sum", "average", "avg", "mean", "rate", "ratio",
                    "of", "what", "is", "show", "me", "our", "calculate",
                    "how", "much", "was", "overall", "please"} for word in rest.split()):
        plan = AnalysisPlan(dataset_version=dv.id, metric=metric, description=metric.name,
                            aggregations=[Aggregation(func=expected_func, column=metric.id)])
        return PlannerResult(outcome=PlannerOutcome.PLAN, plan=plan, matched_columns=[metric.id])

    # The local planner still resolves dimensions, time windows and literal filters.
    cols = [c for c in dv.columns if c.role != ColumnRole.MEASURE and
            (not metric.date_column or not c.is_temporal or c.id == metric.date_column)]
    result = DEFAULT_PLANNER.plan(question, dv.model_copy(update={"columns": [*cols, metric.measure()]}))
    if result.plan:
        plan = result.plan
        aggs = plan.comparison_period.metric_aggregations if plan.comparison_period else plan.aggregations
        if len(aggs) != 1 or aggs[0].column != metric.id or aggs[0].func not in {"sum", "mean"}:
            return PlannerResult(outcome=PlannerOutcome.ABSTAIN,
                                 reason="Ask for the shared metric overall, a trend, or a breakdown by a dimension.")
        aggs[0].func = expected_func
        plan.metric = metric
    return result


def evaluate_metric_on_version(
    metric: MetricDefinition,
    dv: DatasetVersion,
    settings: Settings,
    *,
    group_by: str | None = None,
    time_grain: TimeGrain | None = None,
    filters: list[Filter] | None = None,
) -> dict[str, Any]:
    """Evaluate a saved shared metric on a dataset version via bounded execution."""
    from .compiler import compile_plan
    from .executor import execute_compiled
    from .validator import validate_plan

    base_filters = list(filters or [])
    expected_func = metric.expected_aggregation()
    overall_plan = AnalysisPlan(
        dataset_version=dv.id,
        metric=metric,
        filters=base_filters,
        aggregations=[Aggregation(func=expected_func, column=metric.id)],
        description=f"Evaluate {metric.name}",
    )
    overall_issues = validate_plan(overall_plan, dv, settings)
    errors = [issue for issue in overall_issues if issue.is_error]
    if errors:
        return {
            "metric": metric.model_dump(mode="json"),
            "formula": metric.formula(),
            "dataset_version": dv.id,
            "valid": False,
            "issues": [issue.model_dump(mode="json") for issue in overall_issues],
            "overall_value": None,
            "overall_sql": None,
            "breakdown": None,
        }

    compiled_overall = compile_plan(overall_plan, dv, settings)
    overall_exec = execute_compiled(dv.parquet_path, compiled_overall, settings)
    overall_value = overall_exec.rows[0][0] if overall_exec.rows else None

    breakdown: dict[str, Any] | None = None
    issues_all = list(overall_issues)
    target_group = group_by or (metric.date_column if time_grain else None)
    if target_group:
        group_plan = AnalysisPlan(
            dataset_version=dv.id,
            metric=metric,
            group_by=[target_group],
            time_grain=time_grain,
            filters=base_filters,
            aggregations=[Aggregation(func=expected_func, column=metric.id)],
            limit=settings.default_limit,
            description=f"Evaluate {metric.name} by {target_group}",
        )
        group_issues = validate_plan(group_plan, dv, settings)
        issues_all.extend(group_issues)
        if not any(issue.is_error for issue in group_issues):
            compiled_group = compile_plan(group_plan, dv, settings)
            group_exec = execute_compiled(dv.parquet_path, compiled_group, settings)
            breakdown = {
                "columns": group_exec.columns,
                "rows": group_exec.rows,
                "row_count": group_exec.row_count,
                "truncated": group_exec.truncated,
                "sql": compiled_group.sql,
            }

    return {
        "metric": metric.model_dump(mode="json"),
        "formula": metric.formula(),
        "dataset_version": dv.id,
        "valid": not any(issue.is_error for issue in issues_all),
        "issues": [issue.model_dump(mode="json") for issue in issues_all],
        "overall_value": overall_value,
        "overall_sql": compiled_overall.sql,
        "breakdown": breakdown,
    }
