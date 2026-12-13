"""HTTP surface smoke test."""

from __future__ import annotations

from fastapi.testclient import TestClient

from prism.api import build_app


def _client(service) -> TestClient:
    return TestClient(build_app(service=service))


def test_health(service):
    with _client(service) as client:
        response = client.get("/health")
        assert response.status_code == 200
        assert response.json()["status"] == "ok"


def test_upload_preview_run_and_read(service, sample_csv_bytes):
    with _client(service) as client:
        upload = client.post(
            "/datasets",
            files={"file": ("sales.csv", sample_csv_bytes, "text/csv")},
        )
        assert upload.status_code == 200
        version_id = upload.json()["id"]

        preview = client.post(
            "/plans/preview",
            json={
                "dataset_version": version_id,
                "question": "Which region contributed most to the October-to-November revenue decline?",
            },
        )
        assert preview.status_code == 200
        assert preview.json()["outcome"] == "plan"

        run = client.post(
            "/analyses",
            json={"dataset_version": version_id, "plan": preview.json()["plan"]},
        )
        assert run.status_code == 200
        body = run.json()
        assert body["outcome"] == "job"

        job = client.get(f"/jobs/{body['job_id']}").json()
        assert job["job"]["state"] == "SUCCEEDED"

        analysis = client.get(f"/analyses/{body['analysis_id']}").json()
        assert analysis["result"]["row_count"] == 4
        assert analysis["evidence"]["dataset_hash"]
        assert analysis["evidence"]["plan_hash"]


def test_unknown_dataset_is_404(service):
    with _client(service) as client:
        assert client.get("/versions/nope:v1").status_code == 404


def test_cors_allows_the_ui_origin(service):
    with _client(service) as client:
        response = client.get("/health", headers={"Origin": "http://localhost:5173"})
        assert response.status_code == 200
        assert response.headers["access-control-allow-origin"] == "http://localhost:5173"


def test_preview_rows_is_bounded_and_read_only(service, sample_csv_bytes):
    with _client(service) as client:
        upload = client.post(
            "/datasets",
            files={"file": ("sales.csv", sample_csv_bytes, "text/csv")},
        )
        assert upload.status_code == 200
        version_id = upload.json()["id"]

        preview = client.get(f"/versions/{version_id}/rows?offset=0&limit=2")
        assert preview.status_code == 200
        body = preview.json()
        assert body["dataset_version"] == version_id
        assert body["total_rows"] == 16
        assert body["offset"] == 0
        assert body["limit"] == 2
        assert len(body["rows"]) == 2
        assert "region" in body["columns"]

        page2 = client.get(f"/versions/{version_id}/rows?offset=2&limit=2")
        assert page2.status_code == 200
        assert page2.json()["rows"] != body["rows"]

        # Limit is capped server-side; the endpoint stays bounded.
        capped = client.get(f"/versions/{version_id}/rows?offset=0&limit=9999")
        assert capped.status_code == 200
        assert capped.json()["limit"] <= 200
        assert len(capped.json()["rows"]) <= 200
