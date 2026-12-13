"""Generate the demo retail dataset: data/sample_sales.csv.

The data is synthetic but built around a known story so the demo question
("which region contributed most to the October-to-November revenue decline?")
has a verifiable answer: North declines hardest.
"""

from __future__ import annotations

import csv
import random
from calendar import monthrange
from datetime import date
from pathlib import Path

REGIONS = ["North", "South", "East", "West"]
CHANNELS = ["Online", "Retail", "Partner"]
CATEGORY_PRICES = {"Electronics": 220.0, "Apparel": 45.0, "Home": 90.0, "Grocery": 12.0}
CATEGORY_WEIGHTS = [2, 3, 3, 2]

# Non-default month multipliers: everything else is 1.0.
REGION_MONTH_MULTIPLIER = {
    "North": {10: 1.00, 11: 0.42},
    "South": {10: 1.00, 11: 1.03},
    "East": {10: 1.00, 11: 1.07},
    "West": {10: 1.00, 11: 0.96},
}

YEAR = 2026
ROWS_PER_REGION_MONTH = 280


def build_rows() -> list[dict]:
    rng = random.Random(20261128)
    rows: list[dict] = []
    order = 0
    for month in range(1, 12):
        days_in_month = monthrange(YEAR, month)[1]
        for region in REGIONS:
            multiplier = REGION_MONTH_MULTIPLIER.get(region, {}).get(month, 1.0)
            for _ in range(ROWS_PER_REGION_MONTH):
                day = rng.randint(1, days_in_month)
                category = rng.choices(list(CATEGORY_PRICES), weights=CATEGORY_WEIGHTS)[0]
                unit_price = round(CATEGORY_PRICES[category] * rng.uniform(0.7, 1.4), 2)
                units_sold = rng.randint(1, 40)
                revenue = round(units_sold * unit_price * multiplier, 2)
                margin = rng.uniform(0.12, 0.38)
                order += 1
                rows.append(
                    {
                        "order_id": f"ORD-{order:06d}",
                        "order_date": date(YEAR, month, day).isoformat(),
                        "region": region,
                        "channel": rng.choice(CHANNELS),
                        "product_category": category,
                        "units_sold": units_sold,
                        "unit_price": unit_price,
                        "revenue": revenue,
                        "profit": round(revenue * margin, 2),
                    }
                )
    return rows


def build_churn_rows() -> list[dict]:
    rng = random.Random(20261129)
    tiers = ["Starter", "Growth", "Enterprise"]
    contracts = ["Monthly", "Annual", "Two-Year"]
    regions = ["North", "South", "East", "West"]
    rows: list[dict] = []
    for i in range(1, 601):
        tier = rng.choices(tiers, weights=[4, 4, 2])[0]
        contract = rng.choices(contracts, weights=[5, 3, 2])[0]
        region = regions[i % 4]
        tenure = rng.randint(1, 48)
        base_charge = {"Starter": 29.0, "Growth": 79.0, "Enterprise": 199.0}[tier]
        monthly_charge = round(base_charge * rng.uniform(0.9, 1.25), 2)
        tickets = rng.randint(0, 7) if contract == "Monthly" else rng.randint(0, 3)
        usage = round(max(5.0, min(100.0, 78.0 - tickets * 7.5 + rng.uniform(-15, 18))), 1)
        risk = (contract == "Monthly") * 1.4 + tickets * 0.45 - tenure * 0.04 - usage * 0.02
        churned = "yes" if risk > 0.35 else "no"
        month = (i % 11) + 1
        day = rng.randint(1, monthrange(2026, month)[1])
        rows.append(
            {
                "customer_id": f"CUST-{i:05d}",
                "signup_date": date(2026, month, day).isoformat(),
                "region": region,
                "plan_tier": tier,
                "contract_type": contract,
                "tenure_months": tenure,
                "monthly_charge": monthly_charge,
                "support_tickets": tickets,
                "usage_score": usage,
                "churned": churned,
            }
        )
    return rows


def build_housing_rows() -> list[dict]:
    rng = random.Random(20261130)
    neighborhoods = {"Downtown": 340.0, "Harbor": 290.0, "Midtown": 245.0, "Suburbs": 185.0}
    prop_types = ["Condo", "Townhouse", "Single-Family"]
    rows: list[dict] = []
    for i in range(1, 601):
        nb = list(neighborhoods)[i % 4]
        ptype = prop_types[i % 3]
        area = rng.randint(650, 3400)
        bedrooms = max(1, min(6, round(area / 600)))
        bathrooms = max(1, min(4, round(bedrooms * 0.75)))
        age_years = rng.randint(0, 55)
        ppsf = neighborhoods[nb] * (1.08 if ptype == "Single-Family" else 1.0)
        noise = rng.uniform(0.92, 1.08)
        price = round((area * ppsf + bedrooms * 12000 - age_years * 1100) * noise, 0)
        month = (i % 11) + 1
        day = rng.randint(1, monthrange(2026, month)[1])
        rows.append(
            {
                "listing_id": f"LIST-{i:05d}",
                "listed_date": date(2026, month, day).isoformat(),
                "neighborhood": nb,
                "property_type": ptype,
                "area_sqft": area,
                "bedrooms": bedrooms,
                "bathrooms": bathrooms,
                "age_years": age_years,
                "price": price,
            }
        )
    return rows


def _write_csv(target: Path, rows: list[dict]) -> None:
    target.parent.mkdir(parents=True, exist_ok=True)
    with target.open("w", newline="", encoding="utf-8") as handle:
        writer = csv.DictWriter(handle, fieldnames=list(rows[0].keys()))
        writer.writeheader()
        writer.writerows(rows)
    print(f"Wrote {len(rows):,} rows to {target}")


def main() -> None:
    data_dir = Path(__file__).resolve().parents[1] / "data"
    _write_csv(data_dir / "sample_sales.csv", build_rows())
    _write_csv(data_dir / "customer_churn.csv", build_churn_rows())
    _write_csv(data_dir / "housing_regression.csv", build_housing_rows())


if __name__ == "__main__":
    main()
