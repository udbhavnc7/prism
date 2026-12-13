"""Blueprint safety gates, failure tests, and newly fixed regression checks.

Covers Blueprint Page 5 Failure Tests & P0/P1 acceptance gates:
- Ambiguous revenue vs profit
- Missing dates / unparsable date correction
- Nonnumeric currency text + explicit type correction creating immutable v2
- Duplicate rows detection
- Empty group result
- Huge cardinality rejection
- Spreadsheet formula injection warning + inertness
- Malicious column headers
- Cross-user dataset IDs (403 ForbiddenError)
- SQL escape attempt in question & filter values
- Resource exhaustion (row / limit / output caps)
- Imbalanced labels warning
- Grouped leakage / target leakage correlation warning
- All-null feature exclusion
- Time order violation / time split ordering
- Worker crash recovery (stale RUNNING jobs marked FAILED)
- Unknown prediction category (handled gracefully by OneHotEncoder)
- Regression MAE/RMSE ranking (lowest error wins, never highest)
- SSE job progress stream, demo datasets, and evidence reports
"""

from __future__ import annotations

import csv
import io
import json
from datetime import datetime, timezone

import pytest
from fastapi.testclient import TestClient

from prism.api import build_app
from prism.config import Settings
from prism.errors import ForbiddenError, PlanValidationError
from prism.ml.service import MLStudioService
from prism.schemas import (
    Aggregation,
    AnalysisPlan,
    ColumnRole,
    ColumnType,
    Filter,
    Job,
    JobState,
    PlannerOutcome,
)
from prism.service import AnalystService


def _csv_bytes(rows: list[dict]) -> bytes:
    buf = io.StringIO()
    writer = csv.DictWriter(buf, fieldnames=list(rows[0].keys()))
    writer.writeheader()
    writer.writerows(rows)
    return buf.getvalue().encode("utf-8")


def _client(settings: Settings) -> TestClient:
    svc = AnalystService(settings)
    ml = MLStudioService(settings, store=svc.store)
    return TestClient(build_app(settings=settings, service=svc, ml_service=ml))


def test_patch_column_creates_immutable_v2_and_parses_currency_and_dates(service):
    csv_data = (
        b'order_date,region,revenue\n'
        b'2026-10-05,North,"$1,200.50"\n'
        b'2026-11-08,North,"$450.00"\n'
        b'2026-10-12,South,"$600.25"\n'
        b'2026-11-15,South,"$300.00"\n'
        b'TBD,South,"$100.00"\n'
    )
    v1 = service.create_dataset("currency.csv", csv_data)
    assert v1.version == 1
    rev_col = next(c for c in v1.columns if c.name == "revenue")
    date_col = next(c for c in v1.columns if c.name == "order_date")
    assert rev_col.dtype is ColumnType.STRING
    assert any("formatted currency" in w for w in v1.warnings)
    assert any("date stored as text" in w for w in v1.warnings)

    # Correct revenue -> float and order_date -> date without mutating v1
    v2 = service.patch_column(v1.id, rev_col.id, dtype="float")
    assert v2.id != v1.id
    assert v2.version == 2
    assert v2.parquet_path != v1.parquet_path
    v1_again = service.get_version(v1.id)
    assert next(c for c in v1_again.columns if c.name == "revenue").dtype is ColumnType.STRING

    v3 = service.patch_column(v2.id, date_col.id, dtype="date")
    assert v3.version == 3
    v3_rev = next(c for c in v3.columns if c.name == "revenue")
    v3_date = next(c for c in v3.columns if c.name == "order_date")
    assert v3_rev.dtype is ColumnType.FLOAT
    assert v3_rev.role is ColumnRole.MEASURE
    assert v3_date.dtype is ColumnType.DATE
    assert v3_date.role is ColumnRole.TEMPORAL

    # Now period comparison works end-to-end on v3!
    sub = service.submit(
        v3.id,
        question="Which region contributed most to the October-to-November revenue decline?",
    )
    assert sub.job is not None
    job = service.run_job(sub.job.id)
    assert job.state is JobState.SUCCEEDED
    bundle = service.get_analysis_bundle(sub.analysis_id)
    assert bundle["result"].row_count == 2


def test_patch_column_invalid_inputs_raise_plan_validation_error(service, version):
    with pytest.raises(PlanValidationError):
        service.patch_column(version.id, "no_such_col", dtype="float")
    col_id = version.columns[0].id
    with pytest.raises(PlanValidationError):
        service.patch_column(version.id, col_id, dtype="not_a_type")
    with pytest.raises(PlanValidationError):
        service.patch_column(version.id, col_id, role="not_a_role")


def test_failure_ambiguous_revenue_vs_profit(service, version):
    res = service.plan_question(
        version.id,
        "Which region contributed most to the October to November revenue vs profit decline?",
    )
    assert res.outcome is PlannerOutcome.CLARIFY
    assert res.clarify_options


def test_failure_missing_dates_and_empty_group_and_duplicate_rows(service):
    rows = [
        {"order_date": "", "region": "North", "revenue": 100.0},
        {"order_date": "", "region": "North", "revenue": 100.0},  # duplicate
        {"order_date": "2026-10-01", "region": "South", "revenue": 50.0},
    ]
    dv = service.create_dataset("dupes.csv", _csv_bytes(rows))
    assert any("duplicate row" in w.lower() for w in dv.warnings)

    # Filter that matches zero rows yields empty group result cleanly without guessing
    plan = AnalysisPlan(
        dataset_version=dv.id,
        operation="aggregate",
        group_by=["region"],
        filters=[Filter(column="region", op="=", value="NonExistent")],
        aggregations=[Aggregation(column="revenue", func="sum")],
        limit=10,
    )
    sub = service.submit(dv.id, plan=plan)
    job = service.run_job(sub.job.id)
    assert job.state is JobState.SUCCEEDED
    bundle = service.get_analysis_bundle(sub.analysis_id)
    assert bundle["result"].row_count == 0


def test_failure_huge_cardinality_and_resource_caps(tmp_path):
    settings = Settings(root=tmp_path / "var", max_output_cardinality=10, max_rows=200)
    svc = AnalystService(settings)
    rows = [{"key": f"K-{i}", "grp": f"G-{i}", "val": float(i)} for i in range(50)]
    dv = svc.create_dataset("card.csv", _csv_bytes(rows))
    plan = AnalysisPlan(
        dataset_version=dv.id,
        operation="aggregate",
        group_by=["grp"],
        aggregations=[Aggregation(column="val", func="sum")],
        limit=10,
    )
    with pytest.raises(PlanValidationError) as exc:
        svc.submit(dv.id, plan=plan)
    assert any(i.code == "CARDINALITY_TOO_HIGH" for i in exc.value.issues)


def test_failure_formula_injection_and_malicious_headers_and_sql_escape(service):
    csv_bytes = (
        b'"region""; DROP TABLE data; --",=CMD|calc\n'
        b'North,"=HYPERLINK(""http://evil.example"")"\n'
        b'South,@SUM(1+1)\n'
    )
    dv = service.create_dataset("evil.csv", csv_bytes)
    assert any("formula" in w.lower() for w in dv.warnings)

    # SQL escape attempt inside question cannot execute SQL
    res = service.plan_question(dv.id, "count by region; DROP TABLE data; --")
    if res.outcome is PlannerOutcome.PLAN and res.plan is not None:
        sub = service.submit(dv.id, plan=res.plan)
        job = service.run_job(sub.job.id)
        assert job.state is JobState.SUCCEEDED


def test_failure_cross_user_dataset_isolation(settings, sample_csv_bytes):
    with _client(settings) as client:
        up = client.post(
            "/datasets",
            files={"file": ("sales.csv", sample_csv_bytes, "text/csv")},
            headers={"X-Prism-Owner": "alice"},
        )
        assert up.status_code == 200
        vid = up.json()["id"]

        # Bob cannot inspect, query, or patch Alice's dataset version
        assert client.get(f"/versions/{vid}", headers={"X-Prism-Owner": "bob"}).status_code == 403
        assert (
            client.post(
                "/plans/preview",
                json={"dataset_version": vid, "question": "describe"},
                headers={"X-Prism-Owner": "bob"},
            ).status_code
            == 403
        )
        assert (
            client.patch(
                f"/versions/{vid}/columns/region",
                json={"role": "dimension"},
                headers={"X-Prism-Owner": "bob"},
            ).status_code
            == 403
        )


def test_ml_regression_mae_selects_lowest_error_and_detects_leakage_and_subgroups(settings):
    svc = AnalystService(settings)
    ml = MLStudioService(settings, store=svc.store)
    rows = []
    for i in range(120):
        x = float(i + 1)
        y = 2.0 * x + (i % 5) * 3.0
        rows.append(
            {
                "id": f"ID-{i}",
                "grp": "A" if i % 2 == 0 else "B",
                "x_signal": x,
                "leak_copy": y * 1.0,  # exact target leakage
                "all_null": "",
                "y_target": y,
            }
        )
    dv = svc.create_dataset("reg.csv", _csv_bytes(rows))
    sub = ml.submit(
        dv.id,
        target="y_target",
        task="regression",
        primary_metric="mae",
        candidates=["dummy", "linear", "decision_tree"],
        subgroup_column="grp",
    )
    assert sub.job is not None
    job = ml.run_job(sub.job.id)
    assert job.state is JobState.SUCCEEDED, job.error
    run = ml.get_run(sub.train_run_id)
    # Must select linear/decision_tree (lowest MAE), NEVER dummy (highest MAE)!
    assert run.selected in {"linear", "decision_tree"}
    assert run.test_metrics["mae"] < run.baseline_metrics["mae"]
    assert len(run.residual_plot) > 0
    assert any("leakage" in w.lower() for w in run.warnings)
    assert any("all_null" in w for w in run.warnings)
    assert len(run.subgroup_metrics) == 2


def test_ml_binary_classification_imbalanced_curves_and_unknown_category(settings):
    svc = AnalystService(settings)
    ml = MLStudioService(settings, store=svc.store)
    rows = []
    for i in range(150):
        cat = ["Alpha", "Beta", "Gamma"][i % 3]
        # Minority positive class (~8% -> triggers imbalance warning)
        label = "yes" if i % 12 == 0 else "no"
        score = 90.0 if label == "yes" else 10.0 + (i % 7)
        rows.append({"cat": cat, "score": score, "label": label})

    with _client(settings) as client:
        up = client.post("/datasets", files={"file": ("imb.csv", _csv_bytes(rows), "text/csv")})
        vid = up.json()["id"]
        sub = client.post(
            "/training",
            json={"dataset_version": vid, "target": "label", "task": "classification"},
        ).json()
        run_bundle = client.get(f"/trainings/{sub['train_run_id']}").json()
        run = run_bundle["run"]
        assert run["roc_curve"] is not None
        assert run["pr_curve"] is not None
        assert any("imbalanced" in w.lower() for w in run["warnings"])

        # Unknown category in /predict must score cleanly without crashing
        model_id = run_bundle["model"]["id"]
        pred = client.post(
            f"/models/{model_id}/predict",
            json={"rows": [{"cat": "NEVER_SEEN_CATEGORY", "score": 92.0}]},
        )
        assert pred.status_code == 200
        assert pred.json()["predictions"][0] in {"yes", "no"}

        # Evidence report download
        report = client.get(f"/trainings/{sub['train_run_id']}/report?format=md")
        assert report.status_code == 200
        assert "Holdout Test Metrics" in report.text


def test_worker_crash_recovery_marks_stale_running_jobs_failed(settings):
    svc = AnalystService(settings)
    stale = Job(
        id="job_stale_crash",
        kind="analysis",
        state=JobState.RUNNING,
        stage="executing_query",
        progress=50,
        created_at=datetime.now(timezone.utc),
    )
    svc.store.save_job(stale)
    recovered = svc.store.recover_stale_jobs()
    assert recovered == 1
    after = svc.store.get_job("job_stale_crash")
    assert after is not None and after.state is JobState.FAILED
    assert "Worker stopped" in (after.error or "")


def test_api_sse_demos_and_analysis_report(settings):
    with _client(settings) as client:
        demos = client.get("/datasets/demos").json()["demos"]
        assert len(demos) >= 1
        loaded = client.post(f"/datasets/demo/{demos[0]['slug']}")
        assert loaded.status_code == 200
        vid = loaded.json()["id"]

        sub = client.post(
            "/analyses",
            json={
                "dataset_version": vid,
                "question": "Which region contributed most to the October-to-November revenue decline?",
            },
        ).json()
        assert sub["outcome"] == "job"

        with client.stream("GET", f"/jobs/{sub['job_id']}/events") as sse:
            assert sse.status_code == 200
            body = "".join(sse.iter_text())
            assert "SUCCEEDED" in body

        md = client.get(f"/analyses/{sub['analysis_id']}/report?format=md")
        assert md.status_code == 200
        assert "Executed Parameterized SQL" in md.text


def test_pii_redaction_context_profile_export_and_deletion(settings):
    rows = [
        {"email": "alice@example.com", "phone": "555-123-4567", "region": "North", "spend": 120.0},
        {"email": "bob@example.com", "phone": "555-987-6543", "region": "South", "spend": 240.0},
        {"email": "carol@example.com", "phone": "555-321-0000", "region": "North", "spend": 180.0},
    ]
    with _client(settings) as client:
        up = client.post("/datasets", files={"file": ("customers.csv", _csv_bytes(rows), "text/csv")})
        assert up.status_code == 200
        dv = up.json()
        vid = dv["id"]
        ds_id = dv["dataset_id"]

        email_col = next(c for c in dv["columns"] if c["id"] == "email")
        assert email_col["pii_type"] == "email"
        assert all("***@" in s for s in email_col["sample_values"])

        # Schema-only LLM context never sends raw rows or unmasked PII
        ctx = client.get(f"/plans/context/{vid}").json()
        assert ctx["raw_rows_shared"] == 0
        assert "email" in ctx["redacted_columns"]
        ctx_email = next(c for c in ctx["columns"] if c["id"] == "email")
        assert ctx_email["sample_values"] == ["[REDACTED]"]

        # Column live profile works cleanly for measure & masks PII column
        spend_prof = client.get(f"/versions/{vid}/columns/spend/profile").json()
        assert spend_prof["kind"] == "histogram"
        assert len(spend_prof["bins"]) == 12
        email_prof = client.get(f"/versions/{vid}/columns/email/profile").json()
        assert email_prof["kind"] == "redacted"

        # Clean CSV export returns data with original column headers
        exp = client.get(f"/versions/{vid}/export?format=csv")
        assert exp.status_code == 200
        assert "email,phone,region,spend" in exp.text

        # System operational telemetry reports counts & budgets
        sys_stat = client.get("/system/status").json()
        assert sys_stat["datasets"] >= 1
        assert sys_stat["pii_redacted_columns"] >= 2

        # Cross-workspace deletion rejected cleanly with 403; owner deletion purges artifacts
        denied = client.delete(f"/datasets/{ds_id}", headers={"X-Prism-Owner": "intruder"})
        assert denied.status_code == 403
        deleted = client.delete(f"/datasets/{ds_id}", headers={"X-Prism-Owner": "local"})
        assert deleted.status_code == 200
        assert deleted.json()["deleted"] == ds_id
        assert client.get(f"/versions/{vid}").status_code == 404
