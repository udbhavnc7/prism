"""Shared fixtures. The test dataset is small and fully known, so every
expected number in the assertions is derived by hand rather than by the code
under test.
"""

from __future__ import annotations

import csv
import io

import pytest

from prism.config import Settings
from prism.service import AnalystService

# revenue by region-month, designed so North causes 75% of a total -800 decline
TARGETS: dict[tuple[str, str], list[float]] = {
    ("North", "2026-10"): [600.0, 400.0],  # 1000
    ("North", "2026-11"): [250.0, 150.0],  # 400  -> -600
    ("South", "2026-10"): [300.0, 300.0],  # 600
    ("South", "2026-11"): [250.0, 250.0],  # 500  -> -100
    ("East", "2026-10"): [200.0, 200.0],   # 400
    ("East", "2026-11"): [175.0, 175.0],   # 350  -> -50
    ("West", "2026-10"): [150.0, 150.0],   # 300
    ("West", "2026-11"): [125.0, 125.0],   # 250  -> -50
}

CHANNELS = {"North": "Online", "South": "Retail", "East": "Partner", "West": "Online"}


def _sample_rows() -> list[dict]:
    rows: list[dict] = []
    order = 0
    for (region, month), revenues in TARGETS.items():
        for index, revenue in enumerate(revenues):
            order += 1
            day = 1 + index * 10
            rows.append(
                {
                    "order_id": f"ORD-{order:04d}",
                    "order_date": f"{month}-{day:02d}",
                    "region": region,
                    "channel": CHANNELS[region],
                    "category": "Electronics" if index == 0 else "Apparel",
                    "units_sold": 1,
                    "unit_price": revenue,
                    "revenue": revenue,
                    "profit": round(revenue * 0.2, 2),
                }
            )
    return rows


@pytest.fixture
def sample_rows() -> list[dict]:
    return _sample_rows()


@pytest.fixture
def sample_csv_bytes() -> bytes:
    rows = _sample_rows()
    buffer = io.StringIO()
    writer = csv.DictWriter(buffer, fieldnames=list(rows[0].keys()))
    writer.writeheader()
    writer.writerows(rows)
    return buffer.getvalue().encode("utf-8")


@pytest.fixture
def settings(tmp_path) -> Settings:
    return Settings(root=tmp_path / "var")


@pytest.fixture
def service(settings) -> AnalystService:
    return AnalystService(settings)


@pytest.fixture
def version(service, sample_csv_bytes):
    return service.create_dataset("sales.csv", sample_csv_bytes)


@pytest.fixture
def column():
    """Look up a profiled column by its original name."""

    def _find(dv, name: str):
        for c in dv.columns:
            if c.name == name:
                return c
        raise AssertionError(
            f"column {name!r} not found; available: {[c.name for c in dv.columns]}"
        )

    return _find
