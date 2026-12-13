"""Typed domain models for the what-if (scenario) calculator.

A scenario is not a prediction and not a causal model. It recomputes one
grouped aggregation twice - once over the data as it is (the *base*), and once
after applying a single, explicit, uniform adjustment to one measure (the
*scenario*) - and reports the difference per group.

Two rules carry over unchanged from the other PRISM modes: the plan is typed
and independently validated before anything runs, and every displayed number
comes out of a bounded execution over one immutable dataset version. The
scenario must state its assumptions explicitly, so a `ScenarioManifest` always
carries them rather than hiding them.
"""

from __future__ import annotations

import hashlib
import json
from datetime import datetime
from typing import Any, Literal

from pydantic import BaseModel, Field

from ..schemas import Filter

# How the adjustment transforms each row's measure value.
AdjustmentMode = Literal["pct", "absolute"]
ADJUSTMENT_MODES: tuple[AdjustmentMode, ...] = ("pct", "absolute")

# The bounded reductions a group can use. All exist in DuckDB and ignore NULLs.
ScenarioAgg = Literal["sum", "mean", "median", "min", "max", "count"]
SCENARIO_AGGS: tuple[ScenarioAgg, ...] = ("sum", "mean", "median", "min", "max", "count")


class ScenarioAdjustment(BaseModel):
    """One explicit, uniform change applied to the measure on every row in scope.

    ``mode`` "pct" multiplies each value by ``1 + value``; ``mode`` "absolute"
    adds ``value`` to each value. The change is uniform: every row in scope gets
    exactly the same treatment.
    """

    column: str
    mode: AdjustmentMode = "pct"
    value: float


class ScenarioPlan(BaseModel):
    """What to recompute, and which single adjustment to simulate on top."""

    dataset_version: str
    measure_column: str
    aggregation: ScenarioAgg = "sum"
    group_by: list[str] = Field(default_factory=list)
    filters: list[Filter] = Field(default_factory=list)
    adjustment: ScenarioAdjustment | None = None
    limit: int | None = None
    description: str | None = None


class ScenarioProposal(BaseModel):
    """A proposed `ScenarioPlan` plus the reasoning for its automatic choices."""

    outcome: Literal["plan", "clarify", "abstain"]
    plan: ScenarioPlan | None = None
    question: str | None = None
    reason: str | None = None
    measure_column: str | None = None
    auto_decisions: list[str] = Field(default_factory=list)
    # Columns the rules keep out, and why - reported up front.
    withheld: list[str] = Field(default_factory=list)


class ScenarioRow(BaseModel):
    """One group's base value, its scenario value, and the derived difference."""

    group: list[Any] = Field(default_factory=list)
    base: float
    scenario: float
    delta: float
    delta_pct: float | None = None


class ScenarioManifest(BaseModel):
    """Exactly what was recomputed, and the assumptions it rests on."""

    measure_column: str
    measure_name: str
    aggregation: str
    group_columns: list[str] = Field(default_factory=list)
    group_names: list[str] = Field(default_factory=list)
    adjustment_column: str
    adjustment_name: str
    adjustment_mode: str
    adjustment_value: float
    groups: int = 0
    rows_scanned: int = 0
    # Explicit statements the scenario rests on, surfaced rather than hidden.
    assumptions: list[str] = Field(default_factory=list)
    warnings: list[str] = Field(default_factory=list)


class ScenarioRun(BaseModel):
    """The record of one bounded scenario.

    Created when the job is queued (the plan and the fields derivable from it)
    and completed when the job executes: the base/scenario rows, the manifest,
    the SQL that produced them and the explanation.
    """

    id: str
    job_id: str
    dataset_version: str
    dataset_hash: str
    plan: ScenarioPlan | None = None
    plan_hash: str
    measure_name: str | None = None
    group_columns: list[str] = Field(default_factory=list)
    group_names: list[str] = Field(default_factory=list)
    rows: list[ScenarioRow] = Field(default_factory=list)
    manifest: ScenarioManifest | None = None
    # The parameterized SQL the worker actually ran, for auditability.
    queries: list[str] = Field(default_factory=list)
    warnings: list[str] = Field(default_factory=list)
    explanation: str | None = None
    library_versions: dict[str, str] = Field(default_factory=dict)
    created_at: datetime


def plan_hash(plan: ScenarioPlan) -> str:
    """Stable hash over the semantic content of a scenario plan."""
    payload = plan.model_dump(mode="json", exclude_none=True)
    blob = json.dumps(payload, sort_keys=True, separators=(",", ":"))
    return hashlib.sha256(blob.encode("utf-8")).hexdigest()[:16]
