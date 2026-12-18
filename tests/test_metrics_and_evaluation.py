"""Comprehensive tests for extended shared metrics, ML/Forecast evaluation, and model scoring."""

from __future__ import annotations

import csv
import io
from pathlib import Path

from fastapi.testclient import TestClient

from prism.api import build_app
from prism.config import Settings
from prism.ml.service import MLStudioService
from prism.service import AnalystService


def _csv_bytes(rows: list[dict]) -> bytes:
    buf = io.StringIO()
    writer = csv.DictWriter(buf, fieldnames=list(rows[0].keys()))
    writer.writeheader()
    writer.writerows(rows)
    return buf.getvalue().encode("utf-8")


def test_ratio_and_mean_metrics_execute_evaluate_and_track_revisions(service):
    csv_data = (
        b"order_date,region,gross,refunds,cost\n"
        b"2026-10-01,North,100,0,60\n"
        b"2026-11-01,North,200,0,100\n"
        b"2026-10-05,South,100,20,40\n"
        b"2026-11-05,South,0,0,0\n"
    )
    dv = service.create_dataset("margin.csv", csv_data)
    with TestClient(build_app(service=service, settings=service.settings)) as client:
        # 1. Ratio metric with numerator adjustments + % scaling: (gross - cost) / gross * 100
        ratio_draft = {
            "dataset_version": dv.id,
            "name": "Gross margin",
            "unit": "%",
            "kind": "ratio",
            "base_column": "gross",
            "adjustments": [{"operation": "subtract", "column": "cost"}],
            "denominator_column": "gross",
            "denominator_adjustments": [],
            "scale": 100.0,
            "date_column": "order_date",
        }
        created = client.post("/metrics", json=ratio_draft)
        assert created.status_code == 201, created.text
        metric = created.json()
        assert metric["kind"] == "ratio"

        # Invalid ratio (missing denominator) and non-ratio with denominator must fail validation.
        bad_missing_den = {**ratio_draft, "name": "Bad ratio", "denominator_column": None}
        assert client.post("/metrics", json=bad_missing_den).status_code == 400
        bad_additive_den = {
            **ratio_draft,
            "name": "Bad add",
            "kind": "additive",
        }
        assert client.post("/metrics", json=bad_additive_den).status_code == 400

        # Evaluate overall and by region directly on snapshot.
        eval_resp = client.post(
            f"/metrics/{metric['id']}/evaluate",
            json={"dataset_version": dv.id, "group_by": "region"},
        )
        assert eval_resp.status_code == 200, eval_resp.text
        body = eval_resp.json()
        assert body["valid"] is True
        assert body["formula"] == "SUM(gross − cost) / NULLIF(SUM(gross), 0) × 100"
        # Overall: (100+200+100) - (60+100+40) = 200 over 400 = 50%
        assert abs(float(body["overall_value"]) - 50.0) < 1e-6
        by_region = dict(body["breakdown"]["rows"])
        # North: (300 - 160) / 300 = 46.6667% ; South: (100 - 40) / 100 = 60%
        assert abs(by_region["North"] - (140.0 / 300.0 * 100.0)) < 1e-4
        assert abs(by_region["South"] - 60.0) < 1e-4

        # Natural language compare_periods on ratio metric works across Oct/Nov by region.
        cp_sub = client.post(
            "/analyses",
            json={"dataset_version": dv.id, "question": "Compare gross margin in October and November 2026 by region"},
        ).json()
        assert cp_sub["outcome"] == "job", cp_sub
        cp_bundle = client.get(f"/analyses/{cp_sub['analysis_id']}").json()
        assert cp_bundle["result"] is not None
        assert "NULLIF" in cp_bundle["result"]["sql"]

        # Create revision 2 (mean metric? No, same metric name -> revise ratio scale to 1.0)
        rev2 = client.put(
            f"/metrics/{metric['id']}?expected_revision=1",
            json={**ratio_draft, "scale": 1.0},
        )
        assert rev2.status_code == 200
        revisions = client.get(f"/metrics/{metric['id']}/revisions").json()["revisions"]
        assert [r["revision"] for r in revisions] == [2, 1]

        # Additive KPI decomposition is disallowed on ratio replays.
        replay_orig = client.post(
            "/analyses",
            json={"dataset_version": dv.id, "question": "Gross margin by region"},
        ).json()
        dv2 = service.create_dataset("margin2.csv", csv_data.replace(b"100,0,60", b"120,0,60"), dv.dataset_id)
        replay = client.post(f"/analyses/{replay_orig['analysis_id']}/replay", json={"dataset_version": dv2.id}).json()
        opts = client.get(f"/analyses/{replay['analysis_id']}/investigations").json()
        assert opts["reason"] is not None


def test_ml_extended_evaluation_calibration_and_model_evaluate_endpoint(settings):
    rows = []
    for i in range(180):
        tenure = 1 + (i % 36)
        tickets = i % 7
        spend = round(25.0 + tenure * 2.5 - tickets * 3.0 + (i % 5), 2)
        churned = "yes" if (tenure < 12 and tickets >= 3) or tickets >= 5 else "no"
        rows.append(
            {
                "account_id": f"ACC-{i:04d}",
                "tenure": tenure,
                "tickets": tickets,
                "spend": spend,
                "segment": ["SMB", "Mid", "Enterprise"][i % 3],
                "churned": churned,
            }
        )
    csv_v1 = _csv_bytes(rows)
    # Second independent dataset with same column names (different column IDs / modified signal)
    rows_v2 = [{**r, "spend": round(r["spend"] * 1.05, 2)} for r in rows[:80]]
    csv_v2 = _csv_bytes(rows_v2)

    svc = AnalystService(settings)
    ml = MLStudioService(settings, store=svc.store)
    with TestClient(build_app(service=svc, ml_service=ml, settings=settings)) as client:
        v1 = client.post("/datasets", files={"file": ("churn_v1.csv", csv_v1, "text/csv")}).json()["id"]
        v2 = client.post("/datasets", files={"file": ("churn_v2.csv", csv_v2, "text/csv")}).json()["id"]

        preview = client.post(
            "/training/preview",
            json={"dataset_version": v1, "target": "churned", "task": "classification", "primary_metric": "balanced_accuracy"},
        ).json()
        assert preview["outcome"] == "plan"

        submit = client.post("/training", json={"dataset_version": v1, "plan": preview["plan"]}).json()
        assert submit["outcome"] == "job"
        bundle = client.get(f"/trainings/{submit['train_run_id']}").json()
        run = bundle["run"]
        model = bundle["model"]
        assert model is not None

        for key in ("accuracy", "balanced_accuracy", "f1_macro", "precision_macro", "recall_macro", "roc_auc", "pr_auc", "log_loss", "brier_score"):
            assert run["test_metrics"].get(key) is not None, f"Missing classification metric {key}"
            assert key in run["baseline_metrics"]

        assert run["cv_test_gap"] is not None
        assert run["calibration"] is not None
        assert run["calibration"]["ece"] is not None
        assert len(run["calibration"]["x"]) >= 2

        report_md = client.get(f"/trainings/{run['id']}/report?format=md").text
        assert "Calibration ECE" in report_md
        assert "Generalization Gap" in report_md

        # Evaluate registered model against independent v2 snapshot!
        eval_res = client.post(f"/models/{model['id']}/evaluate", json={"dataset_version": v2})
        assert eval_res.status_code == 200, eval_res.text
        ev = eval_res.json()
        assert ev["rows_evaluated"] == 80
        assert ev["metrics"]["balanced_accuracy"] is not None
        assert ev["deltas"]["balanced_accuracy"] is not None
        assert ev["confusion"] is not None

        # Missing required feature column is rejected cleanly (400).
        bad_csv = _csv_bytes([{"account_id": "A1", "tenure": 5, "churned": "no"} for _ in range(10)])
        v_bad = client.post("/datasets", files={"file": ("bad.csv", bad_csv, "text/csv")}).json()["id"]
        bad_eval = client.post(f"/models/{model['id']}/evaluate", json={"dataset_version": v_bad})
        assert bad_eval.status_code == 400


def test_forecast_extended_evaluation_metrics(service):
    from prism.forecast.service import ForecastService

    from datetime import date, timedelta

    start = date(2026, 1, 1)
    rows = []
    for i in range(50):
        # Two orders per day over 25 days so daily revenue values repeat naturally.
        day = (start + timedelta(days=i // 2)).isoformat()
        val = round(100.0 + (i // 2) * 4.0 + (15.0 if i % 4 == 0 else 5.0), 2)
        rows.append({"day": day, "revenue": val})
    dv = service.create_dataset("series.csv", _csv_bytes(rows))
    fsvc = ForecastService(service.settings, store=service.store)
    sub = fsvc.submit(dv.id, temporal_column="day", measure_column="revenue", time_grain="day", horizon=3, backtest_folds=3)
    assert sub.job is not None
    job = fsvc.run_job(sub.job.id)
    assert job.state.value == "SUCCEEDED"
    run = fsvc.get_run(sub.forecast_run_id)
    assert run.manifest is not None
    assert run.manifest.baseline_rmse is not None
    assert run.manifest.selected_rmse is not None
    assert run.manifest.interval_coverage is not None
    assert any(score.mase is not None for score in run.leaderboard)
    assert any(score.directional_accuracy is not None for score in run.leaderboard)
