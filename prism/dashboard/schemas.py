"""Typed domain models for saved dashboards and chart editing.

A dashboard pins *executed* analyses. Each item references an analysis id whose
result artifact was produced by a bounded execution over an immutable dataset
version, and carries a `ChartSpec` the analyst may edit (chart type, axes,
series and title). Editing a chart never changes a number - it only re-presents
the executed rows - and every edit is validated against the columns of that
executed result, so a chart can never reference a column that was not returned.

Two rules carry over unchanged from the other PRISM modes: the plan behind a
pinned chart is typed and was independently validated before it ran, and every
number the dashboard shows comes from that execution rather than from the
dashboard itself.
"""

from __future__ import annotations

from datetime import datetime
from typing import Literal

from pydantic import BaseModel, Field

from ..schemas import ChartSpec

# The chart types a saved (or edited) chart may use. Kept in step with the
# `ChartSpec` literal so an edit cannot introduce a type the renderer lacks.
ChartType = Literal["bar", "line", "scatter", "histogram", "box", "table"]
CHART_TYPES: tuple[ChartType, ...] = (
    "bar",
    "line",
    "scatter",
    "histogram",
    "box",
    "table",
)

# Chart types that read an x axis of categories (or values) and one or more
# value columns. A table ignores x entirely, which the validator enforces.
TABLE = "table"


class DashboardItem(BaseModel):
    """One chart pinned to a dashboard.

    The item names the *executed* analysis it re-presents, the immutable dataset
    version that analysis ran over, and the chart spec as it currently stands
    (the rule-chosen default, or the analyst's edited version).
    """

    id: str
    analysis_id: str
    dataset_version: str
    title: str
    chart: ChartSpec
    note: str | None = None
    added_at: datetime
    # Set when the analyst edits the chart away from its rule-chosen default.
    edited: bool = False


class Dashboard(BaseModel):
    """A named, ordered collection of pinned charts."""

    id: str
    name: str
    description: str | None = None
    owner: str = "local"
    items: list[DashboardItem] = Field(default_factory=list)
    created_at: datetime
    updated_at: datetime
