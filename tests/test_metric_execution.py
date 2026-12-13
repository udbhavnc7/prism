from copy import deepcopy

from fastapi.testclient import TestClient

from prism.api import build_app


def test_shared_metric_across_analyst_dashboard_and_replay(service):
    csv = (b"region,gross,refunds,booked\nNorth,100,10,2026-10-01\nNorth,50,,2026-11-01\n"
           b"South,40,5,2026-10-01\nSouth,,1000,2026-11-01\n")
    first = service.create_dataset("sales.csv", csv)
    second = service.create_dataset("sales.csv", csv.replace(b"100,10", b"120,10"), first.dataset_id)
    with TestClient(build_app(service=service, settings=service.settings)) as client:
        draft = {"dataset_version": first.id, "name": "Net revenue", "unit": "USD", "base_column": "gross",
                 "adjustments": [{"column": "refunds", "operation": "subtract"}], "date_column": "booked"}
        definition = client.post("/metrics", json=draft).json()
        assert definition["revision"] == 1

        def execute(question, dv=first):
            sub = client.post("/analyses", json={"question": question, "dataset_version": dv.id}).json()
            assert sub["outcome"] == "job", sub
            bundle = client.get("/analyses/" + sub["analysis_id"]).json()
            assert bundle["result"], bundle
            return bundle

        overall = execute("What is net revenue?")
        assert overall["result"]["rows"] == [[175]]
        assert list(overall["result"]["units"].values()) == ["USD"]
        by_region = execute("Net revenue by region")
        assert dict(by_region["result"]["rows"]) == {"North": 140, "South": 35}
        cp = execute("Compare net revenue by region in October and November 2026")
        assert cp["analysis"]["plan"]["comparison_period"]["temporal_column"] == "booked"
        assert "COALESCE" in cp["result"]["sql"]
        original_id = by_region["analysis"]["id"]
        board = client.post("/dashboards", json={"name": "Finance"}).json()["id"]
        pinned = client.post(f"/dashboards/{board}/items", json={"analysis_id": original_id}).json()
        assert pinned["charts"][0]["analysis"]["plan"]["metric"] == definition
        url = f"/metrics/{definition['id']}?expected_revision=1"
        assert client.put(url, json={**draft, "adjustments": []}).json()["revision"] == 2
        assert execute("Net revenue")["result"]["rows"] == [[190]]
        assert client.get(f"/dashboards/{board}").json()["charts"][0]["result"] == by_region["result"]
        replay = client.post(f"/analyses/{original_id}/replay", json={"dataset_version": second.id}).json()
        diff = client.get(f"/analyses/{replay['analysis_id']}/comparison").json()
        assert diff["metric"] == definition
        assert float(diff["rows"][0]["cells"][0]["delta"]) == 20
        assert diff["rows"][0]["key"] == {"region": "North"}
        # A compatible, independently uploaded dataset can use the workspace metric.
        assert execute("Net revenue", service.create_dataset("other.csv", csv))["result"]["rows"] == [[190]]

        for modification in [{"unit": "EUR"}, {"revision": 50}, {"base_column": "refunds"}]:
            plan = deepcopy(by_region["analysis"]["plan"])
            plan["metric"].update(modification)
            refused = client.post("/analyses", json={"dataset_version": first.id, "plan": plan})
            assert refused.status_code == 400
        incompatible = service.create_dataset("partial.csv", b"region,gross\nNorth,100\n", first.dataset_id)
        preview = client.get(f"/analyses/{original_id}/replay-preview", params={"dataset_version": incompatible.id}).json()
        assert not preview["valid"]
        assert any("refunds" in issue["message"] for issue in preview["issues"])
