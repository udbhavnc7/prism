"""Multi-table (join) semantics.

A bounded, validated join of TWO immutable dataset versions over one key pair.
An LLM may propose a typed plan but never produces result numbers: every number
a join reports comes from a bounded execution over the immutable datasets - the
row counts, the key cardinalities, the joined row count, and either a preview of
the joined rows or a group-by aggregation over the joined relation.

Two rules carry over from the other PRISM modes: the plan is typed and
independently validated before anything runs, and the reported numbers are
executed rather than invented. A join relates two recorded versions; it is not a
causal claim.
"""

from __future__ import annotations

from .schemas import (
    JOIN_AGGS,
    JOIN_HOWS,
    SIDES,
    JoinAgg,
    JoinHow,
    JoinManifest,
    JoinPlan,
    JoinProposal,
    JoinRun,
    format_ref,
    parse_ref,
    plan_hash,
)
from .service import JoinSubmission, MultiTableService

__all__ = [
    "JOIN_AGGS",
    "JOIN_HOWS",
    "SIDES",
    "JoinAgg",
    "JoinHow",
    "JoinManifest",
    "JoinPlan",
    "JoinProposal",
    "JoinRun",
    "JoinSubmission",
    "MultiTableService",
    "format_ref",
    "parse_ref",
    "plan_hash",
]
