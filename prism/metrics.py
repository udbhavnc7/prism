"""Workspace metric definitions. All formula operands are typed column references."""

import re

from pydantic import BaseModel, Field

from .errors import PlanValidationError
from .planner import DEFAULT_PLANNER
from .profile import slugify
from .schemas import (
    Aggregation, AnalysisPlan, ColumnRole, DatasetVersion, MetricAdjustment, MetricDefinition,
    MetricText, PlannerOutcome, PlannerResult, ValidationIssue,
)


class MetricDraft(BaseModel):
    dataset_version: str
    name: MetricText
    unit: MetricText
    base_column: str
    adjustments: list[MetricAdjustment] = Field(default_factory=list, max_length=12)
    date_column: str | None = None


def required_columns(metric):
    return [metric.base_column, *(a.column for a in metric.adjustments),
            *([metric.date_column] if metric.date_column else [])]


def binding_issues(metric: MetricDefinition, dv: DatasetVersion) -> list[ValidationIssue]:
    messages = []
    if dv.column(metric.id):
        messages.append(f"A dataset column uses the reserved metric ID '{metric.id}'.")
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
    cols = required_columns(draft)
    if len(cols) != len(set(cols)):
        raise PlanValidationError("Choose a different column for each formula input and reporting date.")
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

    rest = re.sub(pattern, "", text).strip()
    if all(word in {"the", "total", "sum", "of", "what", "is", "show", "me", "our", "calculate",
                    "how", "much", "was", "overall", "please"} for word in rest.split()):
        plan = AnalysisPlan(dataset_version=dv.id, metric=metric, description=metric.name,
                            aggregations=[Aggregation(func="sum", column=metric.id)])
        return PlannerResult(outcome=PlannerOutcome.PLAN, plan=plan, matched_columns=[metric.id])

    # The local planner still resolves dimensions, time windows and literal filters.
    cols = [c for c in dv.columns if c.role != ColumnRole.MEASURE and
            (not metric.date_column or not c.is_temporal or c.id == metric.date_column)]
    result = DEFAULT_PLANNER.plan(question, dv.model_copy(update={"columns": [*cols, metric.measure()]}))
    if result.plan:
        plan = result.plan
        aggs = plan.comparison_period.metric_aggregations if plan.comparison_period else plan.aggregations
        if len(aggs) != 1 or aggs[0].column != metric.id or aggs[0].func != "sum":
            return PlannerResult(outcome=PlannerOutcome.ABSTAIN,
                                 reason="Ask for the shared metric total, a trend, or a breakdown by a dimension.")
        plan.metric = metric
    return result
