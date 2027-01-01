"""Typed domain models.

`AnalysisPlan` is the contract from the blueprint: natural language becomes a
typed, validated plan. The plan references *column ids* from the dataset's
semantic registry, never raw SQL, so it can be validated independently of the
component that produced it.
"""

from __future__ import annotations

from datetime import datetime
from enum import Enum
from typing import Annotated, Any, Literal

from pydantic import BaseModel, Field, StringConstraints

# --------------------------------------------------------------------------
# columns / datasets
# --------------------------------------------------------------------------


class ColumnType(str, Enum):
    INTEGER = "integer"
    FLOAT = "float"
    BOOLEAN = "boolean"
    DATE = "date"
    DATETIME = "datetime"
    STRING = "string"


class ColumnRole(str, Enum):
    DIMENSION = "dimension"
    MEASURE = "measure"
    TEMPORAL = "temporal"
    IDENTIFIER = "identifier"


NUMERIC_TYPES = {ColumnType.INTEGER, ColumnType.FLOAT}
TEMPORAL_TYPES = {ColumnType.DATE, ColumnType.DATETIME}


class SemanticColumn(BaseModel):
    """A profiled column. `id` is the stable handle used inside plans."""

    id: str
    name: str
    dtype: ColumnType
    role: ColumnRole
    nullable: bool = True
    null_count: int = 0
    distinct_count: int | None = None
    min_value: Any = None
    max_value: Any = None
    sample_values: list[Any] = Field(default_factory=list)
    notes: list[str] = Field(default_factory=list)
    pii_type: str | None = None

    @property
    def is_numeric(self) -> bool:
        return self.dtype in NUMERIC_TYPES

    @property
    def is_temporal(self) -> bool:
        return self.dtype in TEMPORAL_TYPES


CsvSeparator = Literal[",", ";", "\t", "|"]


class DatasetVersion(BaseModel):
    """An immutable, content-addressed snapshot of an uploaded dataset."""

    id: str
    dataset_id: str
    version: int
    content_hash: str
    parquet_path: str
    rows: int
    size_bytes: int
    columns: list[SemanticColumn]
    created_at: datetime
    warnings: list[str] = Field(default_factory=list)
    owner: str = "local"
    csv_separator: CsvSeparator | None = None

    def column(self, column_id: str) -> SemanticColumn | None:
        for c in self.columns:
            if c.id == column_id:
                return c
        return None


# --------------------------------------------------------------------------
# analysis plan
# --------------------------------------------------------------------------

MetricText = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=64)]


MetricKind = Literal["additive", "ratio", "mean"]


class MetricAdjustment(BaseModel):
    operation: Literal["add", "subtract"]
    column: str


def _format_metric_terms(
    headers: dict[str, str], base_column: str, adjustments: list[MetricAdjustment]
) -> str:
    parts = [headers.get(base_column, base_column)]
    for term in adjustments:
        parts.extend(["+" if term.operation == "add" else "−", headers.get(term.column, term.column)])
    return " ".join(parts)


class MetricDefinition(BaseModel):
    id: str
    revision: int = Field(ge=1)
    name: MetricText
    unit: MetricText
    kind: MetricKind = "additive"
    base_column: str
    adjustments: list[MetricAdjustment] = Field(default_factory=list, max_length=12)
    denominator_column: str | None = None
    denominator_adjustments: list[MetricAdjustment] = Field(default_factory=list, max_length=12)
    scale: float = Field(default=1.0, gt=0.0, le=1_000_000.0)
    date_column: str | None = None
    # Store original headers as well as parser IDs to catch renamed/colliding slugs.
    headers: dict[str, str]

    def expected_aggregation(self) -> AggFunc:
        return "mean" if self.kind == "mean" else "sum"

    def formula(self) -> str:
        num = _format_metric_terms(self.headers, self.base_column, self.adjustments)
        if self.kind == "mean":
            return f"AVG({num})"
        if self.kind == "ratio" and self.denominator_column:
            den = _format_metric_terms(
                self.headers, self.denominator_column, self.denominator_adjustments
            )
            mult = f" × {self.scale:g}" if self.scale != 1.0 else ""
            return f"SUM({num}) / NULLIF(SUM({den}), 0){mult}"
        return f"SUM({num})"

    def measure(self):
        return SemanticColumn(id=self.id, name=self.name, dtype=ColumnType.FLOAT, role=ColumnRole.MEASURE)


FilterOp = Literal[
    "=", "!=", ">", ">=", "<", "<=", "in", "not_in", "between", "contains", "is_null", "not_null"
]

AggFunc = Literal["sum", "mean", "median", "min", "max", "count", "count_distinct", "stddev"]

Operation = Literal["aggregate", "compare_periods", "distribution", "describe"]

TimeGrain = Literal["day", "week", "month", "quarter", "year"]

ChartHint = Literal["auto", "bar", "line", "scatter", "histogram", "box", "table"]


class Filter(BaseModel):
    column: str
    op: FilterOp
    value: Any = None
    values: list[Any] | None = None


class Aggregation(BaseModel):
    column: str
    func: AggFunc
    alias: str | None = None


class Sort(BaseModel):
    column: str
    direction: Literal["asc", "desc"] = "desc"


class PeriodSpec(BaseModel):
    """Inclusive date window. Dates are ISO-8601 strings or dates."""

    start: str | None = None
    end: str | None = None
    label: str | None = None


class PeriodComparison(BaseModel):
    temporal_column: str
    period_a: PeriodSpec
    period_b: PeriodSpec
    metric_aggregations: list[Aggregation] = Field(default_factory=list)
    group_by: list[str] = Field(default_factory=list)


class AnalysisPlan(BaseModel):
    metric: MetricDefinition | None = None
    dataset_version: str
    operation: Operation = "aggregate"
    group_by: list[str] = Field(default_factory=list)
    time_grain: TimeGrain | None = None
    filters: list[Filter] = Field(default_factory=list)
    aggregations: list[Aggregation] = Field(default_factory=list)
    target_columns: list[str] = Field(default_factory=list)
    sort: list[Sort] = Field(default_factory=list)
    limit: int | None = None
    histogram_bins: int | None = None
    comparison_period: PeriodComparison | None = None
    chart_hint: ChartHint = "auto"
    description: str | None = None


def aggregation_alias(agg: Aggregation) -> str:
    """Deterministic output column name for an aggregation.

    The compiler, the validator and the narration layer all derive the same
    name from the same function, so a plan cannot smuggle in an alias that
    only one of them understands.
    """
    if agg.alias:
        return agg.alias
    return f"{agg.func}_{agg.column}"


# Suffixes for the period columns produced by a `compare_periods` execution.
PERIOD_A_SUFFIX = "_a"
PERIOD_B_SUFFIX = "_b"
DELTA_SUFFIX = "_delta"
PCT_CHANGE_SUFFIX = "_pct_change"
SHARE_SUFFIX = "_share_of_delta"


def period_column(agg: Aggregation, suffix: str) -> str:
    return f"{aggregation_alias(agg)}{suffix}"


def aggregate_output_columns(plan: AnalysisPlan) -> list[str]:
    """Output columns produced by an `aggregate` execution."""
    return list(plan.group_by) + [aggregation_alias(a) for a in plan.aggregations]


def comparison_sql_columns(plan: AnalysisPlan) -> list[str]:
    """Columns the SQL layer emits for a `compare_periods` execution."""
    cp = plan.comparison_period
    if cp is None:
        return []
    cols = list(cp.group_by)
    for agg in cp.metric_aggregations:
        cols.append(period_column(agg, PERIOD_A_SUFFIX))
        cols.append(period_column(agg, PERIOD_B_SUFFIX))
    return cols


def comparison_output_columns(plan: AnalysisPlan) -> list[str]:
    """Full output columns for `compare_periods`, including derived evidence."""
    cp = plan.comparison_period
    if cp is None:
        return []
    cols = list(cp.group_by)
    for agg in cp.metric_aggregations:
        cols.append(period_column(agg, PERIOD_A_SUFFIX))
        cols.append(period_column(agg, PERIOD_B_SUFFIX))
        cols.append(period_column(agg, DELTA_SUFFIX))
        cols.append(period_column(agg, PCT_CHANGE_SUFFIX))
        cols.append(period_column(agg, SHARE_SUFFIX))
    return cols


# --------------------------------------------------------------------------
# results
# --------------------------------------------------------------------------


class ChartSpec(BaseModel):
    type: Literal["bar", "line", "scatter", "histogram", "box", "table"]
    x: str | None = None
    y: list[str] = Field(default_factory=list)
    series: str | None = None
    title: str
    rationale: str


class ResultArtifact(BaseModel):
    """Self-describing evidence for one executed analysis."""

    id: str
    analysis_id: str
    dataset_version: str
    dataset_hash: str
    plan_hash: str
    sql: str
    columns: list[str]
    dtypes: dict[str, str]
    rows: list[list[Any]]
    units: dict[str, str] = Field(default_factory=dict)
    row_count: int
    truncated: bool = False
    filters_applied: list[str] = Field(default_factory=list)
    warnings: list[str] = Field(default_factory=list)
    created_at: datetime


# --------------------------------------------------------------------------
# jobs / runs
# --------------------------------------------------------------------------


class JobState(str, Enum):
    QUEUED = "QUEUED"
    RUNNING = "RUNNING"
    SUCCEEDED = "SUCCEEDED"
    FAILED = "FAILED"
    CANCELLED = "CANCELLED"


class Job(BaseModel):
    id: str
    kind: Literal[
        "analysis", "training", "insight", "forecast", "anomaly", "cluster", "scenario", "join"
    ]
    state: JobState
    owner: str = "local"
    stage: str | None = None
    progress: int = 0
    created_at: datetime
    started_at: datetime | None = None
    finished_at: datetime | None = None
    analysis_id: str | None = None
    train_run_id: str | None = None
    insight_run_id: str | None = None
    forecast_run_id: str | None = None
    anomaly_run_id: str | None = None
    cluster_run_id: str | None = None
    scenario_run_id: str | None = None
    join_run_id: str | None = None
    error: str | None = None


class ValidationIssue(BaseModel):
    severity: Literal["error", "warning"]
    code: str
    message: str
    location: str | None = None

    @property
    def is_error(self) -> bool:
        return self.severity == "error"


class AnalysisRun(BaseModel):
    id: str
    replay_of: str | None = None
    job_id: str
    dataset_version: str
    plan: AnalysisPlan | None = None
    plan_hash: str
    source_question: str | None = None
    sql: str | None = None
    chart: ChartSpec | None = None
    explanation: str | None = None
    warnings: list[str] = Field(default_factory=list)
    created_at: datetime


# --------------------------------------------------------------------------
# planner
# --------------------------------------------------------------------------


class PlannerOutcome(str, Enum):
    PLAN = "plan"
    CLARIFY = "clarify"
    ABSTAIN = "abstain"


class PlannerResult(BaseModel):
    outcome: PlannerOutcome
    plan: AnalysisPlan | None = None
    question: str | None = None
    reason: str | None = None
    matched_columns: list[str] = Field(default_factory=list)
    clarify_options: list[dict[str, str]] = Field(default_factory=list)
