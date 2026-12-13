# PRISM

Evidence-first data analytics and leakage-aware AutoML platform. Natural language compiles into a typed, validated `AnalysisPlan`; only bounded execution over an immutable dataset version produces displayed numbers, charts, reports, and models.

## Highlights

- **Immutable Parquet Versioning:** Raw uploads (CSV, TSV, XLSX, Parquet, JSON) are quarantined unchanged and converted into hashed, versioned Parquet artifacts. Explicit type/role corrections emit new immutable versions (`v2`, `v3`) without mutating historical evidence.
- **Typed Planning & Safe Execution:** `AnalysisPlan` AST validation prevents SQL injection, unbounded cardinality explosions, invalid aggregations, and free-form code execution; DuckDB executes read-only parameterized queries within configurable memory/row/time budgets.
- **Leakage-Aware AutoML Studio:** Stratified/random/group/time splits computed *before* fitting Scikit-Learn `Pipeline`/`ColumnTransformer` imputers, encoders, and scalers; target correlation leakage checks (`|r| >= 0.98`), CV leaderboards comparing against dummy baselines, ROC/PR curves, residual plots, confusion matrices, subgroup metrics, and downloadable `.joblib` pipelines + model cards.
- **Statistical & Simulation Modes:** Multi-testing FDR Insight Discovery, rolling-origin Forecast backtesting with residual prediction intervals, IQR/MAD/Z-score Anomaly detection, Silhouette-selected K-Means clustering, What-If scenario levers, and bounded two-version Joins.
- **Privacy and operations.** PRISM detects common PII, masks planner metadata, records workspace owner labels and reports operational latency. Datasets support CSV and Parquet export.
- **Studio UI:** Fourteen persistent themes with distinct chart palettes, typography, and surfaces. Use Appearance or the command palette (Ctrl+K) to switch. The workspace includes a locally bundled ThreeUI Ribbon Field, a Meridian-style upload button, and a static reduced-motion treatment. Charts support drill-down and pinning to dashboards.

## Share a metric definition

Select a dataset, then open **Shared metrics → Define metric**. Choose a numeric base, zero or more additions or deductions, a unit and an optional reporting date. For example, define Net revenue as the sum of gross sales less refunds and discounts. Missing adjustments count as zero. Rows missing the base value contribute nothing. The unit is a label, with no currency conversion.

Ask AI Analyst for “Net revenue” or “Net revenue by region”. In Dashboards, **Add metric chart → Compute & pin** runs the chosen revision over the active snapshot. Editing the definition creates a revision. Existing results, dashboard charts, evidence reports and replays retain their recorded formula. The latest definition is available on other workspace datasets with matching column IDs, headers and compatible types.

## Refresh a dataset from a source

Open **Source refreshes**, select an existing dataset and choose a source with matching headers and types. Save a schedule in minutes or enter zero for manual runs. You can require columns, enforce a unique non-null key and set a maximum age for the newest UTC date. **Refresh now** records an outcome. Accepted versions appear in **Replay & compare**. Rejected checks leave the previous version available. The scheduler runs while the API is online and picks up overdue schedules at startup.

The example sources use the bundled demo CSVs. To register your own sources, create `sources.json` under `PRISM_STORAGE_DIR` on the server. File paths are absolute or relative to that directory. PostgreSQL uses a DSN supplied to the API process through the named environment variable. Grant the database account read access only to the desired table. Set `order_by` to a unique, stable column so successive exports have consistent row order.

```json
[
  {"name": "Incoming orders", "owner": "local", "file": "incoming/orders.csv"},
  {"name": "Warehouse orders", "owner": "local", "dsn_env": "PRISM_ORDERS_DSN", "schema": "reporting", "table": "orders", "order_by": "order_id"}
]
```

## Replay a saved analysis

Open **Replay & compare** in the Analytics & BI sidebar, on an executed result, or on a pinned dashboard chart. Choose a completed analysis and a newer snapshot of its dataset. **Upload new version** adds a revised file to that same dataset. Review the schema check, then select **Run & compare**. Each replay is saved with a link to the original run and can be reopened from the saved-analysis list.

The comparison aligns composite group keys across the stored results. It reports added, removed, changed and unchanged groups, old and new values, differences and percentage changes. A zero original value has no percentage change. Top-N results cover their returned groups. Histograms show changes to the observed bin ranges as well as counts. Both evidence reports are available for download.

### Investigate the change in a KPI

For a replay of a single sum, open **Investigate KPI change** in the comparison, choose a dimension and select **Run and save breakdown**. Groups are ranked by the magnitude of their change. Positive and negative changes can offset, including when the total stays flat. Choose **Drill into group** to break that group down by a second dimension. Each saved investigation keeps its note, filters, source hashes and four queries for the grouped and overall sums on both versions.

## Quick Start (Local)

### Backend (Python 3.11+)
```powershell
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -e ".[dev]"
.\.venv\Scripts\uvicorn.exe prism.api:app --host 127.0.0.1 --port 8000
```

### Frontend (Node 22)
```powershell
cd web
npm ci
npm run build      # single-origin bundle served automatically by uvicorn at /
# Or run live HMR dev server:
npm run dev        # http://localhost:5173 proxying /api -> 127.0.0.1:8000
```

## Production Docker Deployment

```bash
cp .env.example .env
docker compose up --build -d --wait
```

Open `http://127.0.0.1:8000/` and check `/api/health`. Compose binds to loopback, runs the app as a non-root user and persists data in the `prism_var` volume. Set `PRISM_PORT` to change the host port. To make a trusted team's instance reachable remotely, put it behind an authenticating HTTPS reverse proxy with a request-size limit. An owner header is a client-supplied label. Give mutually untrusted users separate deployments and volumes.

For an upgrade, stop PRISM, back up the whole data volume (SQLite, uploads, Parquet and models), then start the new image with the same volume. Restore the previous image and the matching volume backup together for rollback. Use one Uvicorn worker per instance for the local job runner. To diagnose startup, run `docker compose ps` and `docker compose logs --tail=100 prism`.
- See [docs/THREAT_MODEL.md](docs/THREAT_MODEL.md) for security controls and trust boundaries.

## Contributing and attribution

PRISM’s original application code is licensed under the Apache License, Version 2.0. Third-party components retain their respective licenses. The project blueprint PDF is outside the scope of this code license. [Project license](LICENSE) · [Third-party notices and blueprint provenance](THIRD_PARTY.md)

Development setup, security reporting and third-party attribution are available in the repository. [Contributing](CONTRIBUTING.md) · [Security](SECURITY.md) · [Third-party materials](THIRD_PARTY.md)

## Verification

```powershell
.\.venv\Scripts\python.exe -m pytest -q
.\.venv\Scripts\python.exe benchmarks/run_benchmark.py
cd web; npm run build
```

- Test suite: unit, HTTP API, SSE streaming, AutoML/regression gates, security & PII gates (`tests/`).
- Benchmark suite: deterministic correctness + latency check across Retail Sales, Customer Churn classification (`macro_f1`), and Property Valuation MAE regression (`benchmarks/`).
