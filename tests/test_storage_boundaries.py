from dataclasses import replace

from fastapi.testclient import TestClient

from prism.api import build_app
from prism.service import AnalystService


def test_upload_budget_and_filename_boundaries(settings):
    service = AnalystService(replace(settings, max_upload_bytes=32))
    client = TestClient(build_app(service=service))
    assert client.post("/datasets", files={"file": ("orders.csv", b"x" * 33)}).status_code == 413
    assert client.post("/datasets", files={"file": ("orders.csv", b"qty\n2\n")},
                       data={"dataset_id": "nested/name"}).status_code == 422
    version = service.create_dataset("orders.csv", b"qty\n2\n")
    assert len(list(settings.uploads_dir.iterdir())) == 1
    service.delete_dataset(version.dataset_id)
    assert list(settings.uploads_dir.iterdir()) == []
    assert list(settings.datasets_dir.iterdir()) == []
