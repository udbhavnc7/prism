"""Explicit CSV import separators preserve the original upload and its provenance."""

from __future__ import annotations

import csv
import hashlib
import io
from dataclasses import replace

import pytest
from fastapi.testclient import TestClient

from prism.api import build_app
from prism.schemas import DatasetVersion
from prism.service import AnalystService


@pytest.mark.parametrize("separator", [None, ",", ";", "\t", "|"])
def test_csv_upload_with_separator(service, separator):
    expected_separator = separator if separator is not None else ","
    label = f'quoted {expected_separator} "value"'
    buffer = io.StringIO(newline="")
    writer = csv.writer(buffer, delimiter=expected_separator)
    writer.writerows([["label", "quantity"], [label, 4], ["other", 7]])
    data = buffer.getvalue().encode("utf-8")

    with TestClient(build_app(service=service)) as client:
        result = client.post(
            "/datasets",
            files={"file": ("example.CSV", data, "text/csv")},
            data={} if separator is None else {"separator": separator},
        )
        assert result.status_code == 200
        version = result.json()
        assert version["rows"] == 2
        assert [column["name"] for column in version["columns"]] == ["label", "quantity"]
        assert version["csv_separator"] == expected_separator
        assert version["content_hash"] == hashlib.sha256(data).hexdigest()
        assert [path.read_bytes() for path in service.settings.uploads_dir.iterdir()] == [data]

        stored = client.get(f"/versions/{version['id']}")
        assert stored.json()["csv_separator"] == expected_separator
        preview = client.get(f"/versions/{version['id']}/rows")
        assert preview.status_code == 200
        assert preview.json()["rows"] == [[label, 4], ["other", 7]]


@pytest.mark.parametrize("separator", ["", " ", ";;", ":", "é", r"\t"])
def test_invalid_csv_separator_is_rejected_before_ingest(service, separator):
    with TestClient(build_app(service=service)) as client:
        result = client.post(
            "/datasets",
            files={"file": ("example.csv", b"label,quantity\nA,4\n")},
            data={"separator": separator},
        )
        assert result.status_code == 422
        assert not list(service.settings.uploads_dir.iterdir())
        assert not list(service.settings.datasets_dir.iterdir())
        assert service.store.list_datasets() == []


@pytest.mark.parametrize(
    "filename,data",
    [
        ("example.tsv", b"label\tquantity\nA\t4\n"),
        ("example.txt", b"label\tquantity\nA\t4\n"),
        ("example.json", b'[{"label":"A","quantity":4}]'),
    ],
)
def test_csv_separator_does_not_change_other_formats(service, filename, data):
    with TestClient(build_app(service=service)) as client:
        result = client.post(
            "/datasets", files={"file": (filename, data)}, data={"separator": ";"}
        )
        assert result.status_code == 200
        version = result.json()
        assert version["csv_separator"] is None
        assert [column["name"] for column in version["columns"]] == ["label", "quantity"]
        assert client.get(f"/versions/{version['id']}/rows").json()["rows"] == [["A", 4]]


def test_column_correction_inherits_separator(service):
    with TestClient(build_app(service=service)) as client:
        result = client.post(
            "/datasets",
            files={"file": ("example.csv", b"label;quantity\nA;4\n")},
            data={"separator": ";"},
        )
        assert result.status_code == 200
        original = result.json()
        column = next(c for c in original["columns"] if c["name"] == "quantity")
        corrected = client.patch(
            f"/versions/{original['id']}/columns/{column['id']}",
            json={"dtype": "string"},
        )
        assert corrected.status_code == 200
        new = corrected.json()
        assert new["id"] != original["id"]
        assert new["csv_separator"] == ";"
        assert client.get(f"/versions/{new['id']}").json()["csv_separator"] == ";"
        assert client.get(f"/versions/{original['id']}").json()["csv_separator"] == ";"


def test_legacy_version_without_separator_remains_readable(service):
    original = service.create_dataset("example.csv", b"label,quantity\nA,4\n")
    payload = original.model_dump()
    payload.pop("csv_separator", None)
    legacy = DatasetVersion.model_validate(payload)
    assert legacy.csv_separator is None


@pytest.mark.parametrize(
    "limit",
    [{"max_upload_bytes": 5}, {"max_columns": 1}, {"max_rows": 1}],
)
def test_csv_separator_respects_ingest_limits(settings, limit):
    service = AnalystService(replace(settings, **limit))
    with TestClient(build_app(service=service)) as client:
        result = client.post(
            "/datasets",
            files={"file": ("example.csv", b"label;quantity\nA;4\nB;7\n")},
            data={"separator": ";"},
        )
        assert result.status_code == 413
        assert service.store.list_datasets() == []
        assert not list(service.settings.datasets_dir.iterdir())
