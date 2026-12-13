"""Typed domain models for autonomous insight discovery.

`InsightScanPlan` follows the same contract as `AnalysisPlan` and `TrainPlan`:
it references *column ids* from the dataset's semantic registry, carries no
code, and is independently validated before a scan runs. The plan fixes the
enumeration bounds (which kinds, which measures and dimensions, the minimum
group size, the significance level and the result cap) so a scan is bounded and
reproducible.

An `Insight` records one executed statistic together with the numbers that
produced it. An insight is always either a *descriptive* measurement (a change
or a shape that was directly observed) or a *hypothesis* (an association that
carries a p-value and a corrected q-value), and it says which it is.
"""

from __future__ import annotations

import hashlib
import json
from datetime import datetime
from typing import Literal

from pydantic import BaseModel, Field

from ..schemas import Filter

InsightKind = Literal["period_change", "outlier_group", "distribution", "correlation"]
EvidenceClass = Literal["descriptive", "hypothesis"]

INSIGHT_KINDS: tuple[InsightKind, ...] = (
    "period_change",
    "outlier_group",
    "distribution",
    "correlation",
)


class InsightScanPlan(BaseModel):
    """What to scan, and how tightly to bound the enumeration."""

    dataset_version: str
    # Empty means "every kind the dataset can support".
    kinds: list[InsightKind] = Field(default_factory=list)
    # The column that defines "before" and "after". Required by period changes.
    temporal_column: str | None = None
    # Empty means "every numeric measure". Correlation uses the same list.
    measure_columns: list[str] = Field(default_factory=list)
    # Empty means "every eligible low-cardinality dimension".
    dimension_columns: list[str] = Field(default_factory=list)
    filters: list[Filter] = Field(default_factory=list)
    # A group must hold at least this many non-null rows to be tested.
    min_group_size: int | None = None
    # Family-wise significance level applied after multiple-testing correction.
    alpha: float | None = None
    max_insights: int | None = None
    max_dimensions: int | None = None
    max_groups: int | None = None
    description: str | None = None


class InsightScanProposal(BaseModel):
    """A proposed `InsightScanPlan` plus the reasoning for its automatic choices.

    Mirrors the AI Analyst's `PlannerResult` and the ML Studio's
    `TrainPlanProposal`: the planner proposes and explains, the independent
    validator has the final say before a scan runs.
    """

    outcome: Literal["plan", "clarify", "abstain"]
    plan: InsightScanPlan | None = None
    question: str | None = None
    reason: str | None = None
    temporal_column: str | None = None
    auto_decisions: list[str] = Field(default_factory=list)
    # Columns the scan rules keep out, and why - reported up front.
    withheld: list[str] = Field(default_factory=list)


class Insight(BaseModel):
    """One executed finding.

    Every numeric field is filled from a bounded execution over the dataset
    version; `statement` is a grounded sentence rendered from those same
    numbers, and `columns` lists the column ids the finding is about.
    """

    id: str
    kind: InsightKind
    evidence_class: EvidenceClass
    title: str
    statement: str
    measure: str | None = None
    measure_name: str | None = None
    dimension: str | None = None
    dimension_name: str | None = None
    group_value: str | None = None
    columns: list[str] = Field(default_factory=list)
    # Sample sizes behind the two sides of the comparison.
    n_a: int | None = None
    n_b: int | None = None
    # Values of the two sides (means for group tests, aggregate totals for
    # period changes, or the single measured quantity for a shape finding).
    value_a: float | None = None
    value_b: float | None = None
    delta: float | None = None
    pct_change: float | None = None
    effect_size: float | None = None
    effect_label: str | None = None
    p_value: float | None = None
    q_value: float | None = None
    # The four scoring components, each on [0, 1], and their weighted total.
    score: float = 0.0
    effect_score: float = 0.0
    evidence_score: float = 0.0
    novelty_score: float = 1.0
    relevance_score: float = 1.0
    metrics: dict[str, float | None] = Field(default_factory=dict)
    caveats: list[str] = Field(default_factory=list)


class ScanManifest(BaseModel):
    """Exactly what the scan looked at, and what it did with the results."""

    kinds: list[InsightKind] = Field(default_factory=list)
    measures: list[str] = Field(default_factory=list)
    dimensions: list[str] = Field(default_factory=list)
    temporal_column: str | None = None
    periods: list[str] = Field(default_factory=list)
    candidates_tested: int = 0
    tests_corrected: int = 0
    significant_before: int = 0
    reported: int = 0
    alpha: float = 0.05
    min_group_size: int = 20
    # The largest q-value that was still reported, when any hypothesis survived.
    cutoff_q: float | None = None
    withheld: list[str] = Field(default_factory=list)
    warnings: list[str] = Field(default_factory=list)


class InsightRun(BaseModel):
    """The record of one bounded scan.

    Created when a scan job is queued (the plan and the fields derivable from
    it) and completed when the job executes: the findings, the manifest, the
    SQL that produced them and the explanation are filled in by the worker.
    """

    id: str
    job_id: str
    dataset_version: str
    dataset_hash: str
    plan: InsightScanPlan | None = None
    plan_hash: str
    kinds: list[InsightKind] = Field(default_factory=list)
    insights: list[Insight] = Field(default_factory=list)
    manifest: ScanManifest | None = None
    # The parameterized SQL the worker actually ran, for auditability.
    queries: list[str] = Field(default_factory=list)
    warnings: list[str] = Field(default_factory=list)
    explanation: str | None = None
    library_versions: dict[str, str] = Field(default_factory=dict)
    created_at: datetime


def plan_hash(plan: InsightScanPlan) -> str:
    """Stable hash over the semantic content of a scan plan."""
    payload = plan.model_dump(mode="json", exclude_none=True)
    blob = json.dumps(payload, sort_keys=True, separators=(",", ":"))
    return hashlib.sha256(blob.encode("utf-8")).hexdigest()[:16]
