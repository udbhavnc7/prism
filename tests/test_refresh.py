import json
from fastapi.testclient import TestClient
from prism.api import build_app
from prism.refresh import connection, run_due


def test_scheduled_quality_gate_and_history(service):
    root = service.settings.root
    incoming = root / "incoming.csv"
    header = "id,region,amount,day\n"
    initial = "1,North,10,2020-01-01\n2,South,5,2020-01-02\n"
    version = service.create_dataset("first.csv", (header + initial).encode())
    (root / "sources.json").write_text(json.dumps([{"name": "Orders", "file": "incoming.csv"}]))
    route = f"/datasets/{version.dataset_id}/refresh"
    policy = dict(source="Orders", interval_minutes=15, required=["region"], unique_key="id")
    client = TestClient(build_app(service=service))
    assert client.put(route, json=policy).status_code == 200
    assert client.get(route, headers={"X-Prism-Owner": "elsewhere"}).status_code == 404
    incoming.write_bytes((header + initial).encode())
    assert client.post(route).json()["status"] == "unchanged"
    incoming.write_bytes((header + initial + "2,,9,2020-01-03\n").encode())
    rejected = client.post(route).json()
    assert rejected["status"] == "rejected" and len(rejected["issues"]) == 2
    assert client.put(route, json={**policy, "date_column": "day"}).is_success
    incoming.write_bytes((header + initial).encode())
    assert "Newest day" in client.post(route).json()["issues"][0]
    assert client.put(route, json=policy).is_success
    incoming.write_bytes((header.replace("amount", "total") + initial).encode())
    assert any("Schema changed" in i for i in client.post(route).json()["issues"])
    assert service.store.latest_version(version.dataset_id).id == version.id
    incoming.write_bytes((header + initial + "3,West,9,2020-01-03\n").encode())
    with connection(service) as db:
        db.execute("UPDATE refresh_policies SET due=0")
    run_due(service)
    state = client.get(route).json()
    assert state["runs"][0]["trigger"] == "scheduled"
    assert state["runs"][0]["status"] == "accepted"
    assert state["latest"].endswith(":v2")
    assert len(list(service.settings.datasets_dir.glob("*.parquet"))) == 2
    assert client.put(route, json={**policy, "interval_minutes": 0}).json()["due"] is None
