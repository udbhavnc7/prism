"""Orchestration for saved dashboards and chart editing.

    create a dashboard -> pin an *executed* analysis as a chart
        -> edit that chart's presentation (never its numbers) -> read it back

A dashboard never executes anything. Its charts are pinned to analyses that
already ran, so every number it re-presents was produced by a bounded execution
over an immutable dataset version. A chart edit is validated against the columns
of the executed result it re-presents, so an edit can only re-present rows that
were actually returned - it can never introduce a column or a value.
"""

from __future__ import annotations

import uuid
from datetime import datetime, timezone
from typing import Any

from ..config import DEFAULT_SETTINGS, Settings
from ..errors import NotFoundError, PlanValidationError
from ..schemas import ChartSpec, ValidationIssue
from ..store import Store
from .schemas import CHART_TYPES, TABLE, Dashboard, DashboardItem


def _new_id(prefix: str) -> str:
    return f"{prefix}_{uuid.uuid4().hex[:12]}"


def _utcnow() -> datetime:
    return datetime.now(timezone.utc)


class DashboardService:
    def __init__(self, settings: Settings | None = None, store: Store | None = None) -> None:
        self.settings = settings or DEFAULT_SETTINGS
        self.settings.ensure_dirs()
        self.store = store or Store(self.settings.db_path)

    # -- reads -----------------------------------------------------------

    def get(self, dashboard_id: str) -> Dashboard:
        dashboard = self.store.get_dashboard(dashboard_id)
        if dashboard is None:
            raise NotFoundError(f"Dashboard '{dashboard_id}' was not found.")
        return dashboard

    def list(self, limit: int = 50) -> list[Dashboard]:
        return self.store.list_dashboards(limit)

    def bundle(self, dashboard_id: str) -> dict[str, Any]:
        """A dashboard with each pinned chart resolved to its executed evidence."""
        dashboard = self.get(dashboard_id)
        charts: list[dict[str, Any]] = []
        for item in dashboard.items:
            charts.append(
                {
                    "item": item,
                    "analysis": self.store.get_analysis(item.analysis_id),
                    "result": self.store.get_result_for_analysis(item.analysis_id),
                }
            )
        return {"dashboard": dashboard, "charts": charts}

    # -- dashboard lifecycle ---------------------------------------------

    def create(
        self, name: str, *, description: str | None = None, owner: str = "local"
    ) -> Dashboard:
        now = _utcnow()
        dashboard = Dashboard(
            id=_new_id("dash"),
            name=name.strip() or "Untitled dashboard",
            description=description,
            owner=owner,
            created_at=now,
            updated_at=now,
        )
        self.store.save_dashboard(dashboard)
        return dashboard

    def update(
        self,
        dashboard_id: str,
        *,
        name: str | None = None,
        description: str | None = None,
    ) -> Dashboard:
        dashboard = self.get(dashboard_id)
        changes: dict[str, Any] = {"updated_at": _utcnow()}
        if name is not None:
            changes["name"] = name.strip() or dashboard.name
        if description is not None:
            changes["description"] = description
        updated = dashboard.model_copy(update=changes)
        self.store.save_dashboard(updated)
        return updated

    def delete(self, dashboard_id: str) -> bool:
        if self.store.get_dashboard(dashboard_id) is None:
            raise NotFoundError(f"Dashboard '{dashboard_id}' was not found.")
        return self.store.delete_dashboard(dashboard_id)

    # -- items (pinned charts) -------------------------------------------

    def add_item(
        self,
        dashboard_id: str,
        *,
        analysis_id: str,
        title: str | None = None,
        note: str | None = None,
        chart: ChartSpec | None = None,
    ) -> dict[str, Any]:
        """Pin an executed analysis onto a dashboard as a chart."""
        dashboard = self.get(dashboard_id)
        if len(dashboard.items) >= self.settings.dashboard_max_items:
            raise PlanValidationError(
                f"A dashboard holds at most {self.settings.dashboard_max_items} charts."
            )

        analysis = self.store.get_analysis(analysis_id)
        if analysis is None:
            raise NotFoundError(f"Analysis '{analysis_id}' was not found.")
        result = self.store.get_result_for_analysis(analysis_id)
        if result is None:
            raise NotFoundError(
                f"Analysis '{analysis_id}' has no executed result to pin onto a dashboard."
            )

        chosen = chart or analysis.chart or self._default_chart(result.columns, analysis.id)
        chosen = self._validated(chosen, result.columns)
        item = DashboardItem(
            id=_new_id("dashitem"),
            analysis_id=analysis.id,
            dataset_version=analysis.dataset_version,
            title=(title or chosen.title).strip() or chosen.title,
            chart=chosen,
            note=note,
            added_at=_utcnow(),
            edited=chart is not None,
        )
        return self._store_items(dashboard, [*dashboard.items, item])

    def edit_item(
        self,
        dashboard_id: str,
        item_id: str,
        *,
        chart: ChartSpec | None = None,
        title: str | None = None,
        note: str | None = None,
    ) -> dict[str, Any]:
        """Change how one pinned chart is presented, validated against its result."""
        dashboard = self.get(dashboard_id)
        index = next((i for i, item in enumerate(dashboard.items) if item.id == item_id), None)
        if index is None:
            raise NotFoundError(f"Chart '{item_id}' was not found on this dashboard.")
        item = dashboard.items[index]

        changes: dict[str, Any] = {}
        if chart is not None:
            result = self.store.get_result_for_analysis(item.analysis_id)
            if result is None:
                raise NotFoundError(
                    f"The result behind chart '{item_id}' is no longer available."
                )
            changes["chart"] = self._validated(chart, result.columns)
            changes["edited"] = True
            if title is None:
                changes["title"] = changes["chart"].title
        if title is not None:
            changes["title"] = title.strip() or item.title
        if note is not None:
            changes["note"] = note

        items = list(dashboard.items)
        items[index] = item.model_copy(update=changes)
        return self._store_items(dashboard, items)

    def remove_item(self, dashboard_id: str, item_id: str) -> dict[str, Any]:
        dashboard = self.get(dashboard_id)
        items = [item for item in dashboard.items if item.id != item_id]
        if len(items) == len(dashboard.items):
            raise NotFoundError(f"Chart '{item_id}' was not found on this dashboard.")
        return self._store_items(dashboard, items)

    # -- internals -------------------------------------------------------

    def _store_items(self, dashboard: Dashboard, items: list[DashboardItem]) -> dict[str, Any]:
        updated = dashboard.model_copy(update={"items": items, "updated_at": _utcnow()})
        self.store.save_dashboard(updated)
        return self.bundle(updated.id)

    def _validated(self, chart: ChartSpec, columns: list[str]) -> ChartSpec:
        issues = _chart_issues(chart, columns)
        errors = [issue for issue in issues if issue.is_error]
        if errors:
            raise PlanValidationError(
                "The chart edit does not match the executed result and was not saved.", errors
            )
        return chart

    @staticmethod
    def _default_chart(columns: list[str], analysis_id: str) -> ChartSpec:
        return ChartSpec(
            type="table",
            x=None,
            y=list(columns),
            series=None,
            title=f"Analysis {analysis_id}",
            rationale=(
                "No chart was chosen for this analysis, so the executed result is "
                "shown as a table."
            ),
        )


def _chart_issues(chart: ChartSpec, columns: list[str]) -> list[ValidationIssue]:
    """Check an edited chart against the columns of the executed result."""
    issues: list[ValidationIssue] = []
    known = set(columns)

    if chart.type == TABLE:
        if chart.x:
            issues.append(
                ValidationIssue(
                    severity="warning",
                    code="chart.table_has_x",
                    message="A table has no x axis; the x value is ignored.",
                    location="chart.x",
                )
            )
    elif chart.x and chart.x not in known:
        issues.append(
            ValidationIssue(
                severity="error",
                code="chart.unknown_x",
                message=f"Column '{chart.x}' was not returned by the executed result.",
                location="chart.x",
            )
        )

    for column in chart.y:
        if column not in known:
            issues.append(
                ValidationIssue(
                    severity="error",
                    code="chart.unknown_y",
                    message=f"Column '{column}' was not returned by the executed result.",
                    location="chart.y",
                )
            )
    if chart.series and chart.series not in known:
        issues.append(
            ValidationIssue(
                severity="error",
                code="chart.unknown_series",
                message=f"Column '{chart.series}' was not returned by the executed result.",
                location="chart.series",
            )
        )
    return issues


__all__ = ["CHART_TYPES", "DashboardService"]
