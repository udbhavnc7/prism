from concurrent.futures import ThreadPoolExecutor
from decimal import Decimal

import pytest
from fastapi.testclient import TestClient

from prism.api import build_app
from prism.config import Settings
from prism.service import AnalystService


def upload(client, csv, dataset=None, owner="local"):
    response = client.post("/datasets", files={"file": ("sales.csv", csv, "text/csv")},
                           data={"dataset_id": dataset} if dataset else {}, headers={"X-Prism-Owner": owner})
    assert response.status_code == 200, response.text
    return response.json()


def saved(client, version, **fields):
    result = client.post("/analyses", json={"plan": {"dataset_version": version["id"], **fields},
                                            "dataset_version": version["id"]})
    assert result.status_code == 200, result.text
    return result.json()["analysis_id"]


def replay(client, source, target):
    result = client.post(f"/analyses/{source}/replay", json={"dataset_version": target["id"]})
    assert result.status_code == 200, result.text
    return result.json()["analysis_id"]


def test_replay_evidence_and_group_alignment(service):
    with TestClient(build_app(service=service)) as client:
        v1 = upload(client, "region,revenue\nNorth,10\nWest,4\nEast,0\nSouth,6\n")
        v2 = upload(client, "region,revenue,extra\nEast,9,x\nNorth,7,x\nSouth,6,x\nNew,3,x\n", v1["dataset_id"])
        plan = dict(group_by=["region"], aggregations=[{"func": "sum", "column": "revenue"}],
                    sort=[{"column": "region", "direction": "asc"}], limit=10)
        original_id = saved(client, v1, **plan)
        original = client.get(f"/analyses/{original_id}").json()
        replay_id = replay(client, original_id, v2)
        result = client.get(f"/analyses/{replay_id}").json()
        assert result["analysis"]["replay_of"] == original_id
        assert result["analysis"]["plan"] == {**original["analysis"]["plan"], "dataset_version": v2["id"]}
        assert client.get(f"/analyses/{original_id}").json() == original
        diff = client.get(f"/analyses/{replay_id}/comparison?include_unchanged=true").json()
        assert diff["schema_changes"][0]["column"] == "extra"
        assert diff["before"]["dataset_hash"] == v1["content_hash"]
        assert diff["after"]["dataset_hash"] == v2["content_hash"]
        by_region = {r["key"]["region"]: r for r in diff["rows"]}
        assert Decimal(by_region["North"]["cells"][0]["delta"]) == -3
        assert by_region["North"]["cells"][0]["percent"] == "-30.00"
        assert by_region["East"]["cells"][0]["percent"] is None
        assert by_region["West"]["status"] == "removed"
        assert by_region["New"]["status"] == "added"
        assert by_region["South"]["before_position"] != by_region["South"]["after_position"]
        assert diff["total"] == 5
        assert len(client.get(f"/analyses/{replay_id}/comparison?limit=1&offset=1").json()["rows"]) == 1
        assert {run["id"] for run in client.get("/analyses").json()["analyses"]} == {original_id, replay_id}
        headers = {"X-Prism-Owner": "other"}
        assert client.get("/analyses", headers=headers).json()["analyses"] == []
        assert client.get(f"/analyses/{replay_id}/comparison", headers=headers).status_code == 403


def test_refuse_incompatible_or_unrelated_versions(service):
    with TestClient(build_app(service=service)) as client:
        first = upload(client, "region,revenue\nN,20\nS,30\n")
        source = saved(client, first, group_by=["region"], aggregations=[{"func": "sum", "column": "revenue"}])
        bad = upload(client, "region,total\nN,20\nS,30\n", first["dataset_id"])
        preview = client.get(f"/analyses/{source}/replay-preview", params={"dataset_version": bad["id"]}).json()
        assert not preview["valid"]
        assert any("revenue" in issue["message"] for issue in preview["issues"])
        other = upload(client, "region,revenue\nN,24\n")
        private = upload(client, "region,revenue\nN,24\n", owner="another")
        for version, status in [(bad, 400), (first, 400), (other, 400), (private, 403)]:
            assert client.post(f"/analyses/{source}/replay", json={"dataset_version": version["id"]}).status_code == status
        assert len(client.get("/jobs").json()["jobs"]) == 1


@pytest.mark.parametrize("options", [
    {"aggregations": [{"func": "sum", "column": "revenue"}]},
    {"group_by": ["region", "channel"], "aggregations": [{"func": "sum", "column": "revenue"}]},
    {"operation": "describe", "target_columns": ["revenue"]},
    {"operation": "distribution", "target_columns": ["revenue"], "histogram_bins": 5},
    {"operation": "compare_periods", "comparison_period": {
        "group_by": ["region"], "temporal_column": "order_date",
        "period_a": {"start": "2026-10-01", "end": "2026-10-31"},
        "period_b": {"start": "2026-11-01", "end": "2026-11-30"},
        "metric_aggregations": [{"func": "sum", "column": "revenue"}]}},
])
def test_identical_snapshot_replay(service, sample_csv_bytes, options):
    with TestClient(build_app(service=service)) as client:
        first = upload(client, sample_csv_bytes)
        second = upload(client, sample_csv_bytes, first["dataset_id"])
        replay_id = replay(client, saved(client, first, **options), second)
        diff = client.get(f"/analyses/{replay_id}/comparison").json()
        assert diff["total"] == 0
        assert diff["counts"]["unchanged"] > 0


def test_concurrent_snapshots_keep_distinct_versions(tmp_path):
    settings = Settings(root=tmp_path)
    services = [AnalystService(settings), AnalystService(settings)]
    try:
        first = services[0].create_dataset("data.csv", b"measure\n1\n")
        with ThreadPoolExecutor(max_workers=2) as pool:
            writes = [pool.submit(s.create_dataset, "data.csv", f"measure\n{i}\n".encode(), first.dataset_id)
                      for i, s in enumerate(services, start=2)]
            results = [f.result() for f in writes]
        assert {v.version for v in results} == {2, 3}
        assert len(services[0].store.list_versions(first.dataset_id)) == 3
    finally:
        for svc in services:
            svc.store.close()



def test_null_values_and_limited_result_membership(service):
    with TestClient(build_app(service=service)) as client:
        first = upload(client, "region,revenue\nNorth,3\nSouth,\nWest,1\n")
        second = upload(client, "region,revenue\nNorth,3\nSouth,2\nWest,1\n", first["dataset_id"])
        agg = [{"func": "mean", "column": "revenue", "alias": "avg_sales"}]
        original = saved(client, first, group_by=["region"], aggregations=agg)
        run = replay(client, original, second)
        changed = client.get(f"/analyses/{run}/comparison").json()["rows"]
        assert len(changed) == 1 and changed[0]["key"]["region"] == "South"
        cell = changed[0]["cells"][0]
        assert cell["before"] is None and float(cell["after"]) == 2
        assert cell["delta"] is None and cell["percent"] is None

        top = saved(client, first, group_by=["region"], aggregations=agg,
                    sort=[{"column": "avg_sales", "direction": "desc"}], limit=2)
        run = replay(client, top, second)
        diff = client.get(f"/analyses/{run}/comparison").json()
        assert diff["counts"] == {"added": 1, "removed": 1, "changed": 0, "unchanged": 1}
        assert diff["before"]["input_rows"] == diff["after"]["input_rows"] == 3
