"""Typed domain models for ML Studio.

`TrainPlan` is the contract for the second PRISM mode, in the same spirit as
`AnalysisPlan`: it references *column ids* from the dataset's semantic registry
and never carries code. Everything the studio needs to reproduce a run - the
task, the target, the features, the split and the seed - is explicit, so a run
can be validated independently and replayed.
"""

from __future__ import annotations

from datetime import datetime
from typing import Any, Literal

from pydantic import BaseModel, Field

TrainTask = Literal["classification", "regression"]
SplitStrategy = Literal["random", "stratified", "group", "time"]


class SplitSpec(BaseModel):
    """How the single locked holdout is carved out of the dataset version."""

    strategy: SplitStrategy = "random"
    test_size: float = 0.2
    seed: int = 42
    # Used when strategy == "group": rows sharing a value never straddle the
    # train/test boundary, which prevents grouped leakage.
    group_column: str | None = None
    # Used when strategy == "time": rows are ordered by this column and the
    # holdout is the most recent slice, which prevents future leakage.
    time_column: str | None = None


class TrainPlan(BaseModel):
    dataset_version: str
    task: TrainTask = "classification"
    target_column: str
    # Empty means "every eligible column"; exclusions are always honoured.
    feature_columns: list[str] = Field(default_factory=list)
    exclude_columns: list[str] = Field(default_factory=list)
    split: SplitSpec = Field(default_factory=SplitSpec)
    # Empty means the task's default candidate set.
    candidates: list[str] = Field(default_factory=list)
    # Empty means the task's default metric.
    primary_metric: str | None = None
    cv_folds: int = 3
    random_state: int = 42
    max_features: int | None = None
    subgroup_column: str | None = None
    description: str | None = None


class TrainPlanProposal(BaseModel):
    """A proposed `TrainPlan` plus the reasoning for its automatic choices.

    Mirrors the AI Analyst's `PlannerResult`: the studio proposes, the user
    confirms, and the same independent validator runs on whatever is submitted.
    """

    outcome: Literal["plan", "clarify", "abstain"]
    plan: TrainPlan | None = None
    question: str | None = None
    reason: str | None = None
    target_column: str | None = None
    # Human-readable notes on defaults chosen for the user (metric, split, ...).
    auto_decisions: list[str] = Field(default_factory=list)
    # Columns the leakage rules will withhold, reported up front.
    withheld: list[str] = Field(default_factory=list)
    preprocessing_summary: list[str] = Field(default_factory=list)
    leakage_warnings: list[str] = Field(default_factory=list)


class CandidateResult(BaseModel):
    """Cross-validation record for one candidate. Lower `complexity` is simpler."""

    name: str
    label: str
    complexity: int
    params: dict[str, Any] = Field(default_factory=dict)
    cv_mean: float | None = None
    cv_std: float | None = None
    fit_seconds: float | None = None
    selected: bool = False
    notes: list[str] = Field(default_factory=list)


class SplitManifest(BaseModel):
    """Exactly which rows were used for training and which were held out."""

    strategy: SplitStrategy
    train_rows: int
    test_rows: int
    dropped_rows: int = 0
    train_hash: str
    test_hash: str
    group_column: str | None = None
    time_column: str | None = None
    # Rows whose content appears in both splits; reported, never hidden.
    duplicate_overlap: int = 0
    ordered_by_time: bool = False


class ConfusionMatrix(BaseModel):
    labels: list[str]
    matrix: list[list[int]]


class FeatureImportance(BaseModel):
    column: str
    name: str
    importance: float


class CurveData(BaseModel):
    x: list[float]
    y: list[float]
    auc: float | None = None


class CalibrationCurve(BaseModel):
    x: list[float]
    y: list[float]
    counts: list[int] = Field(default_factory=list)
    ece: float | None = None


class ResidualPoint(BaseModel):
    actual: float
    predicted: float
    residual: float


class SubgroupMetric(BaseModel):
    group: str
    n: int
    metric_value: float | None = None
    note: str | None = None


class TrainRun(BaseModel):
    """The record of one bounded model search.

    Created when a training job is queued (task, target, plan and the fields
    derivable from them) and completed when the job executes: `split`, the
    leaderboard, metrics and the explanation are filled in by the worker.
    """

    id: str
    job_id: str
    dataset_version: str
    dataset_hash: str
    plan: TrainPlan | None = None
    plan_hash: str
    task: TrainTask
    primary_metric: str
    higher_is_better: bool
    target_column: str
    target_name: str
    feature_columns: list[str] = Field(default_factory=list)
    feature_names: list[str] = Field(default_factory=list)
    split: SplitManifest | None = None
    leaderboard: list[CandidateResult] = Field(default_factory=list)
    selected: str | None = None
    test_metrics: dict[str, float | None] = Field(default_factory=dict)
    baseline_metrics: dict[str, float | None] = Field(default_factory=dict)
    confusion: ConfusionMatrix | None = None
    importances: list[FeatureImportance] = Field(default_factory=list)
    roc_curve: CurveData | None = None
    pr_curve: CurveData | None = None
    calibration: CalibrationCurve | None = None
    residual_plot: list[ResidualPoint] = Field(default_factory=list)
    cv_test_gap: float | None = None
    subgroup_column: str | None = None
    subgroup_metrics: list[SubgroupMetric] = Field(default_factory=list)
    classes: list[str] = Field(default_factory=list)
    warnings: list[str] = Field(default_factory=list)
    explanation: str | None = None
    library_versions: dict[str, str] = Field(default_factory=dict)
    created_at: datetime


class ModelVersion(BaseModel):
    """A registered, reproducible model artifact (pipeline + input schema)."""

    id: str
    train_run_id: str
    dataset_version: str
    dataset_hash: str
    plan_hash: str
    task: TrainTask
    target_column: str
    target_name: str
    feature_columns: list[str]
    feature_names: list[str]
    pipeline_path: str
    model_file: str
    input_schema: dict[str, str] = Field(default_factory=dict)
    metrics: dict[str, float | None] = Field(default_factory=dict)
    classes: list[str] = Field(default_factory=list)
    model_card: dict[str, Any] = Field(default_factory=dict)
    created_at: datetime
