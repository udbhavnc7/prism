"""Typed domain models for univariate anomaly detection.

`AnomalyPlan` follows the same contract as the other modes: it references
*column ids* from the dataset's semantic registry, carries no code and is
independently validated before anything runs. The plan fixes the numeric column,
the robust method, the threshold, the single optional grouping column and the
reporting cap, so a scan is bounded and reproducible.

An `AnomalyRun` records the executed rows (the bounded load), each analyzed
group's robust centre and spread, and the flagged points. Every number is either
executed or derived from executed values; a flagged row is unusual relative to
this dataset version, never a claim that it is erroneous or a cause of anything.
"""

from __future__ import annotations

import hashlib
import json
from datetime import datetime
from typing import Literal

from pydantic import BaseModel, Field

from ..schemas import Filter

# The robust univariate methods. Every member is simple, explainable and
# deterministic, so a flagged set can be reproduced exactly.
AnomalyMethod = Literal["iqr", "mad", "zscore"]
ANOMALY_METHODS: tuple[AnomalyMethod, ...] = ("iqr", "mad", "zscore")

METHOD_LABELS: dict[str, str] = {
    "iqr": "IQR (interquartile range)",
    "mad": "MAD (median absolute deviation)",
    "zscore": "Z-score (mean / standard deviation)",
}

# The default sensitivity of each method, in its own units.
METHOD_DEFAULT_THRESHOLDS: dict[str, float] = {"iqr": 1.5, "mad": 3.5, "zscore": 3.0}


class AnomalyPlan(BaseModel):
    """What to scan for anomalies, and how tightly to bound the scan."""

    dataset_version: str
    column: str
    method: AnomalyMethod = "mad"
    # Method-specific sensitivity; None means the method's default threshold.
    threshold: float | None = None
    # Only one grouping column is supported; empty means one overall group.
    group_by: list[str] = Field(default_factory=list)
    filters: list[Filter] = Field(default_factory=list)
    # Reporting cap on the number of flagged points returned.
    limit: int | None = None
    description: str | None = None


class AnomalyProposal(BaseModel):
    """A proposed `AnomalyPlan` plus the reasoning for its automatic choices."""

    outcome: Literal["plan", "clarify", "abstain"]
    plan: AnomalyPlan | None = None
    question: str | None = None
    reason: str | None = None
    column: str | None = None
    auto_decisions: list[str] = Field(default_factory=list)
    # Columns the rules keep out, and why - reported up front.
    withheld: list[str] = Field(default_factory=list)


class AnomalyGroupStat(BaseModel):
    """The robust summary of one analyzed group."""

    group: str | None = None
    count: int
    center: float
    spread: float
    lower: float
    upper: float
    flagged: int


class AnomalyPoint(BaseModel):
    """One flagged value, with its deviation score and direction."""

    group: str | None = None
    value: float
    score: float
    direction: Literal["high", "low"]


class AnomalyManifest(BaseModel):
    """Exactly what the scan looked at, and how it flagged rows."""

    column: str
    column_name: str
    method: str
    threshold: float
    group_column: str | None = None
    rows_scanned: int
    groups_analyzed: int
    anomalies_found: int
    anomalies_reported: int
    # Explicit statements the scan rests on, surfaced rather than hidden.
    assumptions: list[str] = Field(default_factory=list)
    warnings: list[str] = Field(default_factory=list)


class AnomalyRun(BaseModel):
    """The record of one bounded anomaly scan.

    Created when the job is queued (the plan and the fields derivable from it)
    and completed when the job executes: the analyzed groups, the flagged
    points, the SQL that produced the rows and the explanation.
    """

    id: str
    job_id: str
    dataset_version: str
    dataset_hash: str
    plan: AnomalyPlan | None = None
    plan_hash: str
    column_name: str | None = None
    method: str | None = None
    threshold: float | None = None
    rows_scanned: int = 0
    groups: list[AnomalyGroupStat] = Field(default_factory=list)
    anomalies: list[AnomalyPoint] = Field(default_factory=list)
    manifest: AnomalyManifest | None = None
    # The parameterized SQL the worker actually ran, for auditability.
    queries: list[str] = Field(default_factory=list)
    warnings: list[str] = Field(default_factory=list)
    explanation: str | None = None
    library_versions: dict[str, str] = Field(default_factory=dict)
    created_at: datetime


def plan_hash(plan: AnomalyPlan) -> str:
    """Stable hash over the semantic content of an anomaly plan."""
    payload = plan.model_dump(mode="json", exclude_none=True)
    blob = json.dumps(payload, sort_keys=True, separators=(",", ":"))
    return hashlib.sha256(blob.encode("utf-8")).hexdigest()[:16]
