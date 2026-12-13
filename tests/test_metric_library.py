from fastapi.testclient import TestClient

from prism.api import build_app


def test_metric_library_versions_scope_and_binding(service, version):
    draft = dict(name="Net revenue", unit="USD", dataset_version=version.id,
                 base_column="revenue", adjustments=[{"operation": "subtract", "column": "profit"}],
                 date_column="order_date")
    with TestClient(build_app(service=service)) as client:
        created = client.post("/metrics", json=draft)
        assert created.status_code == 201, created.text
        metric = created.json()
        assert metric["revision"] == 1
        assert client.post("/metrics", json=draft).status_code == 409
        url = f"/metrics/{metric['id']}?expected_revision=1"
        updated = client.put(url, json={**draft, "adjustments": []})
        assert updated.json()["revision"] == 2
        assert client.put(url, json=draft).status_code == 409
        assert service.store.get_metric("local", metric["id"], 1).adjustments
        listed = client.get("/metrics", params={"dataset_version": version.id}).json()["metrics"]
        assert len(listed) == 1 and listed[0]["formula"] == "SUM(revenue)" and not listed[0]["issues"]
        private = {"X-Prism-Owner": "other"}
        assert client.get("/metrics", headers=private).json()["metrics"] == []
        assert client.post("/metrics", headers=private, json=draft).status_code == 403
        for changes in ({"base_column": "absent"}, {"base_column": "region"}, {"date_column": "revenue"}):
            assert client.post("/metrics", json={**draft, **changes}).status_code == 400
