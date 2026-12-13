"""HTTP wiring for the anomaly, cluster, scenario and join modes.

Each family is exercised end to end over the API: preview -> submit -> poll the
job -> read the executed run. The dataset is built here rather than shared so the
four modules are tested against data they can actually run on (each needs at
least 30 rows).
"""

from __future__ import annotations

import csv
import io
from datetime import date, timedelta

import pytest
from fastapi.testclient import TestClient

from prism.anomaly.service import AnomalyService
from prism.api import build_app
from prism.cluster.service import ClusterService
from prism.multitable.service import MultiTableService
from prism.scenario.service import ScenarioService


def _csv_bytes(rows: list[dict]) -> bytes:
    buffer = io.StringIO()
    writer = csv.DictWriter(buffer, fieldnames=list(rows[0].keys()))
    writer.writeheader()
    writer.writerows(rows)
    return buffer.getvalue().encode("utf-8")


def _sales_rows() -> list[dict]:
    rows: list[dict] = []
    start = date(2026, 1, 1)
    for index in range(60):
        rows.append(
            {
                "order_id": f"O-{index:03d}",
                "order_date": (start + timedelta(days=index)).isoformat(),
                "region": ["North", "South", "East"][index % 3],
                "units": index % 7 + 1,
                "revenue": 100.0 + (index % 5) * 10.0,
            }
        )
    rows[-1]["revenue"] = 5_000.0  # one unambiguous outlier
    return rows


REGION_ROWS = [
    {"region": "North", "manager": "Alice"},
    {"region": "South", "manager": "Bob"},
    {"region": "East", "manager": "Carol"},
]


@pytest.fixture
def client(settings, service) -> TestClient:
    return TestClient(
        build_app(
            settings,
            service=service,
            anomaly_service=AnomalyService(settings, store=service.store),
            cluster_service=ClusterService(settings, store=service.store),
            scenario_service=ScenarioService(settings, store=service.store),
            join_service=MultiTableService(settings, store=service.store),
        )
    )


def _upload(client: TestClient, filename: str, rows: list[dict]) -> dict:
    response = client.post(
        "/datasets", files={"file": (filename, _csv_bytes(rows), "text/csv")}
    )
    assert response.status_code == 200, response.text
    return response.json()


def _column_id(version: dict, name: str) -> str:
    for column in version["columns"]:
        if column["name"] == name:
            return column["id"]
    raise AssertionError(f"column {name!r} not found")


def _run(client: TestClient, path: str, payload: dict, run_key: str) -> dict:
    preview = client.post(f"{path}/preview", json=payload)
    assert preview.status_code == 200, preview.text
    assert preview.json()["outcome"] == "plan", preview.json()

    submitted = client.post(path, json={**payload, "plan": preview.json()["plan"]})
    assert submitted.status_code == 200, submitted.text
    body = submitted.json()
    assert body["outcome"] == "job", body

    job = client.get(f"/jobs/{body['job_id']}").json()
    assert job["job"]["state"] == "SUCCEEDED", job["job"].get("error")

    run = client.get(f"{path}/{body[run_key]}").json()
    assert run["evidence"]["dataset_hash"]
    return run


def test_anomaly_http(client):
    version = _upload(client, "sales.csv", _sales_rows())
    run = _run(
        client,
        "/anomalies",
        {"dataset_version": version["id"], "column": _column_id(version, "revenue")},
        "anomaly_run_id",
    )
    assert run["run"]["manifest"]["rows_scanned"] == 60
    assert run["run"]["manifest"]["anomalies_found"] >= 1
    assert run["evidence"]["queries"]


def test_cluster_http(client):
    version = _upload(client, "sales.csv", _sales_rows())
    run = _run(
        client,
        "/clusters",
        {"dataset_version": version["id"], "features": [_column_id(version, "units")]},
        "cluster_run_id",
    )
    assert run["run"]["manifest"]["k"] >= 2
    assert len(run["run"]["clusters"]) == run["run"]["manifest"]["k"]


def test_scenario_http(client):
    version = _upload(client, "sales.csv", _sales_rows())
    revenue = _column_id(version, "revenue")
    run = _run(
        client,
        "/scenarios",
        {
            "dataset_version": version["id"],
            "measure_column": revenue,
            "aggregation": "sum",
            "adjustment": {"column": revenue, "mode": "pct", "value": 0.1},
        },
        "scenario_run_id",
    )
    assert run["run"]["manifest"]["assumptions"]  # a scenario must state its assumptions
    assert len(run["run"]["rows"]) > 0
    for row in run["run"]["rows"]:
        # A uniform +10% restatement: the delta is exactly a tenth of the base.
        assert row["scenario"] == pytest.approx(row["base"] * 1.1)
        assert row["delta"] == pytest.approx(row["base"] * 0.1)


def test_join_http(client):
    orders = _upload(client, "sales.csv", _sales_rows())
    regions = _upload(client, "regions.csv", REGION_ROWS)
    run = _run(
        client,
        "/joins",
        {"left_version": orders["id"], "right_version": regions["id"]},
        "join_run_id",
    )
    assert run["run"]["mode"] == "preview"
    assert run["run"]["manifest"]["joined_rows"] == 60
    assert run["run"]["row_count"] == 60
    assert "right_manager" in run["run"]["columns"]
