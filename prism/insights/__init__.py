"""Autonomous insight discovery.

The third PRISM mode. Given a confirmed dataset version, PRISM enumerates a
bounded set of candidate analyses (period changes, outlier groups, distribution
shape and pairwise correlations), executes each one over the immutable Parquet
artifact, validates the sample sizes, applies a multiple-testing correction,
and scores the survivors on effect size, statistical evidence, novelty and
relevance.

Two rules carry over unchanged from the other two modes: the plan is typed and
independently validated before anything runs, and every number a finding reports
comes out of a bounded execution - never out of the scan's own arithmetic over
guessed values. Descriptive measurements are kept apart from statistical
hypotheses, and an association is never presented as evidence of causation.
"""

from __future__ import annotations

from .schemas import (
    INSIGHT_KINDS,
    EvidenceClass,
    Insight,
    InsightKind,
    InsightRun,
    InsightScanPlan,
    InsightScanProposal,
    ScanManifest,
    plan_hash,
)
from .service import InsightService

__all__ = [
    "INSIGHT_KINDS",
    "EvidenceClass",
    "Insight",
    "InsightKind",
    "InsightRun",
    "InsightScanPlan",
    "InsightScanProposal",
    "InsightService",
    "ScanManifest",
    "plan_hash",
]
