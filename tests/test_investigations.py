from decimal import Decimal

from fastapi.testclient import TestClient

from prism.api import build_app


def test_full_kpi_reconciliation_and_saved_drill(service):
    header = b"region,channel,sales\n"
    first = service.create_dataset("orders.csv", header + b"North,Store,10\nSouth,Web,12\nNorth,Web,5\nSouth,Web,3\n")
    second = service.create_dataset("orders.csv", header + b"North,Store,8\nSouth,Web,14\nNorth,Web,3\nSouth,Web,5\n",
                                    first.dataset_id)
    client = TestClient(build_app(service=service))
    plan = dict(dataset_version=first.id, group_by=["region"], limit=1, aggregations=[dict(column="sales", func="sum")])
    original = client.post("/analyses", json=dict(dataset_version=first.id, plan=plan)).json()["analysis_id"]
    replay = client.post(f"/analyses/{original}/replay", json=dict(dataset_version=second.id)).json()["analysis_id"]
    url = f"/analyses/{replay}/investigations"
    assert client.get(url).json()["reason"] is None
    result = client.post(url, json={"dimension": "region", "note": "Include all channels"}).json()
    assert Decimal(result["delta"]) == Decimal(result["residual"]) == 0
    assert {r["key"]: Decimal(r["delta"]) for r in result["rows"]} == {"North": -4, "South": 4}
    assert all(r["share"] is None for r in result["rows"])
    drill = client.post(url, json={"dimension": "channel", "branch": {"dimension": "region", "value": "North"}}).json()
    assert Decimal(drill["delta"]) == -4 and len(drill["rows"]) == 2 and len(drill["evidence"]) == 4
    assert len(client.get(url).json()["saved"]) == 2
    saved = url + "/" + str(result["id"])
    assert client.get(saved).json()["note"] == "Include all channels"
    assert client.get(saved, headers={"X-Prism-Owner": "other"}).status_code == 403
