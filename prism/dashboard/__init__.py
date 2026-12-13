"""Saved dashboards and chart editing.

A dashboard pins *executed* analyses. Each chart re-presents the rows of one
bounded execution over an immutable dataset version; editing a chart changes its
presentation only, never a number, and every edit is validated against the
columns of that executed result. A pinned chart is a restatement of recorded
evidence - it is not a new analysis and not a causal claim.
"""

from __future__ import annotations

from .schemas import CHART_TYPES, ChartType, Dashboard, DashboardItem
from .service import DashboardService

__all__ = [
    "CHART_TYPES",
    "ChartType",
    "Dashboard",
    "DashboardItem",
    "DashboardService",
]
