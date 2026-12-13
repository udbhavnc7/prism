"""Typed domain models for deterministic k-means clustering.

`ClusterPlan` follows the same contract as the other modes: it references
*column ids* from the dataset's semantic registry, carries no code and is
independently validated before anything runs. The plan fixes the feature set
and, optionally, the number of clusters, so a run is bounded and reproducible.

A `ClusterRun` records what the bounded worker actually executed - the feature
rows it loaded, the k it searched, the silhouette and inertia at each candidate
k, and the per-cluster centroids in the original feature units. Clusters are
descriptive groupings; nothing here is invented and nothing is a causal claim.
"""

from __future__ import annotations

import hashlib
import json
from datetime import datetime
from typing import Literal

from pydantic import BaseModel, Field

from ..schemas import Filter


class ClusterPlan(BaseModel):
    """Which features to cluster, and how many clusters to look for."""

    dataset_version: str
    features: list[str] = Field(default_factory=list)
    # None means "search for k by silhouette score".
    n_clusters: int | None = None
    filters: list[Filter] = Field(default_factory=list)
    description: str | None = None


class ClusterProposal(BaseModel):
    """A proposed `ClusterPlan` plus the reasoning for its automatic choices."""

    outcome: Literal["plan", "clarify", "abstain"]
    plan: ClusterPlan | None = None
    question: str | None = None
    reason: str | None = None
    features: list[str] = Field(default_factory=list)
    auto_decisions: list[str] = Field(default_factory=list)
    # Columns the rules keep out, and why - reported up front.
    withheld: list[str] = Field(default_factory=list)


class ClusterSummary(BaseModel):
    """One discovered cluster, described in the original feature units."""

    cluster: int
    size: int
    share: float
    # feature id -> centroid in ORIGINAL units
    centroids: dict[str, float] = Field(default_factory=dict)


class KScore(BaseModel):
    """One candidate k evaluated during the silhouette search."""

    k: int
    silhouette: float | None = None
    inertia: float


class ClusterManifest(BaseModel):
    """Exactly what the worker looked at, and how k was chosen."""

    features: list[str] = Field(default_factory=list)
    feature_names: list[str] = Field(default_factory=list)
    k: int
    k_selected_by: str  # "silhouette" | "fixed"
    silhouette: float | None = None
    inertia: float
    rows_used: int
    rows_dropped: int
    # Explicit statements the clustering rests on, surfaced rather than hidden.
    assumptions: list[str] = Field(default_factory=list)
    warnings: list[str] = Field(default_factory=list)


class ClusterRun(BaseModel):
    """The record of one bounded clustering.

    Created when the job is queued (the plan and the fields derivable from it)
    and completed when the job executes: the chosen k, the per-cluster summaries,
    the candidate scores, the SQL that produced the rows and the explanation.
    """

    id: str
    job_id: str
    dataset_version: str
    dataset_hash: str
    plan: ClusterPlan | None = None
    plan_hash: str
    features: list[str] = Field(default_factory=list)
    feature_names: list[str] = Field(default_factory=list)
    k: int = 0
    clusters: list[ClusterSummary] = Field(default_factory=list)
    k_candidates: list[KScore] = Field(default_factory=list)
    silhouette: float | None = None
    inertia: float = 0.0
    manifest: ClusterManifest | None = None
    # The parameterized SQL the worker actually ran, for auditability.
    queries: list[str] = Field(default_factory=list)
    warnings: list[str] = Field(default_factory=list)
    explanation: str | None = None
    library_versions: dict[str, str] = Field(default_factory=dict)
    created_at: datetime


def plan_hash(plan: ClusterPlan) -> str:
    """Stable hash over the semantic content of a cluster plan."""
    payload = plan.model_dump(mode="json", exclude_none=True)
    blob = json.dumps(payload, sort_keys=True, separators=(",", ":"))
    return hashlib.sha256(blob.encode("utf-8")).hexdigest()[:16]
