"""Typed domain models for multi-table (join) semantics.

A join is a bounded, validated combination of TWO immutable dataset versions
over a single key pair. Column references are *side-qualified*: a plan addresses
a column as ``"left:<column_id>"`` or ``"right:<column_id>"`` so a plan stays a
typed contract and never contains raw SQL.

Two rules carry over unchanged from the other PRISM modes: the plan is typed and
independently validated before anything runs, and every number a join reports
comes out of a bounded execution over immutable datasets - it is never invented.
A join relates two recorded versions; it is not a causal claim.
"""

from __future__ import annotations

import hashlib
import json
from datetime import datetime
from typing import Any, Literal

from pydantic import BaseModel, Field

# How the two versions are combined.
JoinHow = Literal["inner", "left"]
JOIN_HOWS: tuple[JoinHow, ...] = ("inner", "left")

# The bounded reductions the group-by mode can apply to one measure.
JoinAgg = Literal["sum", "mean", "median", "min", "max", "count"]
JOIN_AGGS: tuple[JoinAgg, ...] = ("sum", "mean", "median", "min", "max", "count")

# The two sides a side-qualified reference may name.
SIDES: tuple[str, ...] = ("left", "right")


def parse_ref(ref: str) -> tuple[str, str]:
    """Split a side-qualified reference ``"left:<column_id>"`` into (side, id).

    A reference without a ``":"`` yields ``(text, "")`` so a malformed reference
    is detectable rather than silently accepted.
    """
    text = (ref or "").strip()
    side, sep, column_id = text.partition(":")
    if not sep:
        return text, ""
    return side.strip(), column_id.strip()


def format_ref(side: str, column_id: str) -> str:
    """Encode a (side, column_id) pair as a side-qualified reference."""
    return f"{side}:{column_id}"


class JoinPlan(BaseModel):
    """What to join, on which keys, and which bounded output to return."""

    left_version: str
    right_version: str
    left_key: str
    right_key: str
    how: JoinHow = "inner"
    # Side-qualified group references; empty means a plain preview.
    group_by: list[str] = Field(default_factory=list)
    # Side-qualified measure reference; None selects the preview mode.
    measure: str | None = None
    aggregation: JoinAgg = "sum"
    preview_limit: int | None = None
    description: str | None = None

    @property
    def dataset_version(self) -> str:
        """The store and manifest key on the left version of the join."""
        return self.left_version


class JoinProposal(BaseModel):
    """A proposed `JoinPlan` plus the reasoning for its automatic choices."""

    outcome: Literal["plan", "clarify", "abstain"]
    plan: JoinPlan | None = None
    question: str | None = None
    reason: str | None = None
    auto_decisions: list[str] = Field(default_factory=list)
    # Combinations the rules keep out, and why - reported up front.
    withheld: list[str] = Field(default_factory=list)


class JoinManifest(BaseModel):
    """Exactly what the join looked at, and what the relation looks like."""

    left_version: str
    right_version: str
    left_key: str
    right_key: str
    how: JoinHow
    mode: Literal["aggregate", "preview"]
    left_rows: int = 0
    right_rows: int = 0
    left_key_distinct: int = 0
    right_key_distinct: int = 0
    joined_rows: int = 0
    cardinality: str = ""
    column_count: int = 0
    assumptions: list[str] = Field(default_factory=list)
    warnings: list[str] = Field(default_factory=list)


class JoinRun(BaseModel):
    """The record of one bounded join.

    Created when the job is queued (the plan and the fields derivable from it)
    and completed when the job executes: the bounded preview or aggregation over
    the joined relation, the SQL that produced it and the explanation.
    """

    id: str
    job_id: str
    dataset_version: str
    dataset_hash: str
    left_version: str
    right_version: str
    plan: JoinPlan | None = None
    plan_hash: str
    mode: str = "preview"
    columns: list[str] = Field(default_factory=list)
    rows: list[list[Any]] = Field(default_factory=list)
    row_count: int = 0
    manifest: JoinManifest | None = None
    # The parameterized SQL the worker actually ran, for auditability.
    queries: list[str] = Field(default_factory=list)
    warnings: list[str] = Field(default_factory=list)
    explanation: str | None = None
    library_versions: dict[str, str] = Field(default_factory=dict)
    created_at: datetime


def plan_hash(plan: JoinPlan) -> str:
    """Stable hash over the semantic content of a join plan."""
    payload = plan.model_dump(mode="json", exclude_none=True)
    blob = json.dumps(payload, sort_keys=True, separators=(",", ":"))
    return hashlib.sha256(blob.encode("utf-8")).hexdigest()[:16]
