"""Deterministic k-means clustering over a bounded numeric feature set.

Given a confirmed dataset version, PRISM selects a bounded set of numeric
features, standardizes them, and runs a seeded k-means. When the number of
clusters is not fixed the worker searches a bounded range and picks the k with
the highest silhouette score; the centroids are reported back in the original
feature units.

Two rules carry over unchanged from the other modes: the plan is typed and
independently validated before anything runs, and every number the run reports
comes out of a bounded execution or a deterministic fit over executed values -
it is never invented. Clusters are descriptive groupings; they are not a causal
claim.
"""

from __future__ import annotations

from .schemas import (
    ClusterManifest,
    ClusterPlan,
    ClusterProposal,
    ClusterRun,
    ClusterSummary,
    KScore,
    plan_hash,
)
from .service import ClusterService

__all__ = [
    "ClusterManifest",
    "ClusterPlan",
    "ClusterProposal",
    "ClusterRun",
    "ClusterService",
    "ClusterSummary",
    "KScore",
    "plan_hash",
]
