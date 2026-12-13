"""Univariate anomaly detection over one numeric column of a dataset version.

The sixth PRISM mode. Given a confirmed dataset version, PRISM scans one numeric
column with a robust method (IQR, MAD or z-score), either over all rows or within
each value of a single categorical/temporal column, and reports the rows whose
value sits far from their group's robust centre.

Two rules carry over unchanged from the other modes: the plan is typed and
independently validated before anything runs, and every number the scan reports
comes out of a bounded execution or is derived from executed values - it is never
invented. A flagged row is unusual relative to this dataset version; it is not
necessarily erroneous and it is not a causal claim.
"""

from __future__ import annotations

from .schemas import (
    ANOMALY_METHODS,
    METHOD_DEFAULT_THRESHOLDS,
    METHOD_LABELS,
    AnomalyGroupStat,
    AnomalyManifest,
    AnomalyMethod,
    AnomalyPlan,
    AnomalyPoint,
    AnomalyProposal,
    AnomalyRun,
    plan_hash,
)
from .service import AnomalyService

__all__ = [
    "ANOMALY_METHODS",
    "METHOD_DEFAULT_THRESHOLDS",
    "METHOD_LABELS",
    "AnomalyGroupStat",
    "AnomalyManifest",
    "AnomalyMethod",
    "AnomalyPlan",
    "AnomalyPoint",
    "AnomalyProposal",
    "AnomalyRun",
    "AnomalyService",
    "plan_hash",
]
