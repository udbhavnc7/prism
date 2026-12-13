"""Saved dashboards and chart editing.

The chart a dashboard pins comes from an executed analysis, so the numbers the
assertions rely on are the ones `test_api.py` already fixes by hand (the
region-month dataset reduces the October-to-November decline to four rows).
"""

from __future__ import annotations

import dataclasses

import pytest
from fastapi.testclient import TestClient

from prism.api import build_app
from prism.dashboard.service import DashboardService
from prism.errors import NotFoundError, PlanValidationError
from prism.schemas import ChartSpec

QUESTION = "Which region contributed most to the October-to-November revenue decline?"


@pytest.fixture
def dashboards(settings) -> DashboardService:
    return DashboardService(settings)


@pytest.fixture
def analysis_id(service, version) -> str:
    """Execute one analysis over the sample dataset, by hand, and return its id."""
    submission = service.submit(version.id, question=QUESTION)
    assert submission.job is not None, "the sample question should plan and run"
    service.run_job(submission.job.id)
    assert submission.analysis_id is not None
    return submission.analysis_id


def test_create_list_and_delete(dashboards):
    dashboard = dashboards.create("Revenue review", description="Q4")
    assert dashboard.name == "Revenue review"
    assert dashboard.items == []

    listed = dashboards.list()
    assert [d.id for d in listed] == [dashboard.id]

    updated = dashboards.update(dashboard.id, name="Q4 revenue")
    assert updated.name == "Q4 revenue"

    assert dashboards.delete(dashboard.id) is True
    assert dashboards.list() == []
    with pytest.raises(NotFoundError):
        dashboards.get(dashboard.id)


def test_pin_analysis_uses_the_executed_chart(dashboards, service, analysis_id):
    dashboard = dashboards.create("Revenue review")
    bundle = dashboards.add_item(dashboard.id, analysis_id=analysis_id)

    assert len(bundle["dashboard"].items) == 1
    item = bundle["dashboard"].items[0]
    # The chart defaults to the one the rule engine chose for that analysis.
    assert item.chart.type == service.get_analysis_bundle(analysis_id)["analysis"].chart.type

    pinned = bundle["charts"][0]
    assert pinned["item"].id == item.id
    assert pinned["item"].dataset_version == service.get_analysis_bundle(analysis_id)["analysis"].dataset_version
    # The rows come back from the executed result, not from the dashboard.
    assert pinned["result"].row_count == 4
    assert pinned["item"].edited is False


def test_pin_unknown_analysis_is_404(dashboards):
    dashboard = dashboards.create("Revenue review")
    with pytest.raises(NotFoundError):
        dashboards.add_item(dashboard.id, analysis_id="analysis_missing")


def test_edit_chart_to_a_valid_type_marks_it_edited(dashboards, service, analysis_id):
    dashboard = dashboards.create("Revenue review")
    bundle = dashboards.add_item(dashboard.id, analysis_id=analysis_id)
    item = bundle["dashboard"].items[0]
    columns = service.store.get_result_for_analysis(analysis_id).columns

    edited = dashboards.edit_item(
        dashboard.id,
        item.id,
        chart=ChartSpec(
            type="bar",
            x=columns[0],
            y=[columns[1]],
            series=None,
            title="Decline by group",
            rationale="Set by the analyst.",
        ),
    )
    updated = edited["dashboard"].items[0]
    assert updated.chart.type == "bar"
    assert updated.chart.x == columns[0]
    assert updated.title == "Decline by group"
    assert updated.edited is True
    # Editing a chart never re-runs anything: the rows are unchanged.
    assert edited["charts"][0]["result"].row_count == 4


def test_edit_chart_rejects_a_column_that_was_not_returned(dashboards, analysis_id):
    dashboard = dashboards.create("Revenue review")
    bundle = dashboards.add_item(dashboard.id, analysis_id=analysis_id)
    item = bundle["dashboard"].items[0]

    with pytest.raises(PlanValidationError):
        dashboards.edit_item(
            dashboard.id,
            item.id,
            chart=ChartSpec(
                type="bar",
                x="no_such_column",
                y=[],
                series=None,
                title="Bad",
                rationale="Set by the analyst.",
            ),
        )
    # A rejected edit leaves the stored chart untouched.
    assert dashboards.get(dashboard.id).items[0].chart.type == item.chart.type


def test_remove_item(dashboards, analysis_id):
    dashboard = dashboards.create("Revenue review")
    bundle = dashboards.add_item(dashboard.id, analysis_id=analysis_id)
    item = bundle["dashboard"].items[0]

    emptied = dashboards.remove_item(dashboard.id, item.id)
    assert emptied["dashboard"].items == []
    with pytest.raises(NotFoundError):
        dashboards.remove_item(dashboard.id, item.id)


def test_dashboard_holds_a_bounded_number_of_charts(settings, analysis_id):
    tight = dataclasses.replace(settings, dashboard_max_items=1)
    dashboards = DashboardService(tight)
    dashboard = dashboards.create("Small")
    dashboards.add_item(dashboard.id, analysis_id=analysis_id)
    with pytest.raises(PlanValidationError):
        dashboards.add_item(dashboard.id, analysis_id=analysis_id)


def test_api_round_trip(service, dashboards, analysis_id):
    client = TestClient(build_app(service=service, dashboard_service=dashboards))

    created = client.post("/dashboards", json={"name": "Revenue review"})
    assert created.status_code == 200
    dashboard_id = created.json()["id"]

    pinned = client.post(
        f"/dashboards/{dashboard_id}/items", json={"analysis_id": analysis_id}
    )
    assert pinned.status_code == 200
    item = pinned.json()["dashboard"]["items"][0]
    assert pinned.json()["charts"][0]["result"]["row_count"] == 4

    columns = service.store.get_result_for_analysis(analysis_id).columns
    edited = client.patch(
        f"/dashboards/{dashboard_id}/items/{item['id']}",
        json={
            "chart": {
                "type": "bar",
                "x": columns[0],
                "y": [columns[1]],
                "series": None,
                "title": "Decline by group",
                "rationale": "Set by the analyst.",
            }
        },
    )
    assert edited.status_code == 200
    assert edited.json()["dashboard"]["items"][0]["chart"]["type"] == "bar"

    bad = client.patch(
        f"/dashboards/{dashboard_id}/items/{item['id']}",
        json={
            "chart": {
                "type": "bar",
                "x": "no_such_column",
                "y": [],
                "series": None,
                "title": "Bad",
                "rationale": "Set by the analyst.",
            }
        },
    )
    assert bad.status_code == 400

    removed = client.delete(f"/dashboards/{dashboard_id}/items/{item['id']}")
    assert removed.status_code == 200
    assert removed.json()["dashboard"]["items"] == []

    assert client.delete(f"/dashboards/{dashboard_id}").json() == {"deleted": True}
    assert client.get(f"/dashboards/{dashboard_id}").status_code == 404
