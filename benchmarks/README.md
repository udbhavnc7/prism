# PRISM benchmark corpus

Deterministic correctness/evidence checks, not performance benchmarks.

## Run

```powershell
.\.venv\Scripts\python.exe benchmarks/run_benchmark.py
```

## What it checks

- `compare_periods_revenue_by_region` - executed comparison, row count, key delta/share numbers, dataset/plan hashes and SQL present.
- `aggregate_revenue_by_region` - executed aggregate and key totals.
- `invalid_plan_refused` - invalid plan is refused with `PlanValidationError`, not executed.
- `anomaly_iqr_revenue` - IQR scan executes with evidence; finds the expected high outlier.
- `cluster_revenue_profit_k2` - k-means runs with fixed k and evidence.
- `scenario_revenue_plus_10pct` - what-if recomputation executes with stated assumptions and evidence.
- `join_sales_regions_preview` - two-version inner join executes with evidence and expected row count.

The corpus uses small CSV fixtures in this directory and a temporary `var/` root.
All reported numbers must come from executed runs over immutable dataset versions.