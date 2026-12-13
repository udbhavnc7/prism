"""Exercise real PostgreSQL COPY against the read-only built-in access method catalog."""
import csv
import io
import json
import os
from dataclasses import replace

import pytest

from prism.errors import ResourceLimitError
from prism.refresh import RefreshPolicy, configure, read_source, run_refresh


@pytest.mark.skipif(not os.getenv("PRISM_TEST_POSTGRES"), reason="requires a PostgreSQL test server")
def test_postgres_snapshot(service):
    spec = dict(name="Catalog", schema="pg_catalog", table="pg_am", order_by="amname", dsn_env="PRISM_TEST_POSTGRES")
    name, content = read_source(spec, service.settings)
    rows = list(csv.DictReader(io.StringIO(content.decode("utf-8"))))
    methods = [r["amname"] for r in rows]
    assert "btree" in methods and methods == sorted(methods)
    first = service.create_dataset(name, content)
    (service.settings.root / "sources.json").write_text(json.dumps([spec]))
    configure(service, first.dataset_id, "local", RefreshPolicy(source="Catalog", unique_key="amname"))
    assert run_refresh(service, first.dataset_id, "local")["status"] == "unchanged"
    with pytest.raises(ResourceLimitError):
        read_source(spec, replace(service.settings, max_upload_bytes=8))
