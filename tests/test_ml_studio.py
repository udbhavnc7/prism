"""ML Studio: propose -> validate -> train -> register, plus leakage rules.

Training needs more rows than the analysis fixtures use, so these tests build
their own small, fully known dataset: region and channel are balanced by
construction and the leakage columns (identifier, temporal) are known, so the
split arithmetic and feature selection are asserted against hand-derived values.
"""

from __future__ import annotations

import csv
import io
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from prism.api import build_app
from prism.errors import PlanValidationError
from prism.ml.schemas import SplitSpec, TrainPlan
from prism.ml.service import MLStudioService
from prism.schemas import JobState
from prism.service import AnalystService

REGIONS = ["North", "South", "East", "West"]
CHANNELS = ["Online", "Retail", "Partner"]
ROW_COUNT = 240


def _rows(n: int = ROW_COUNT) -> list[dict]:
    rows: list[dict] = []
    for i in range(n):
        units = 1 + (i % 20)
        price = 10.0 + (i % 7) * 5.0
        revenue = round(units * price, 2)
        rows.append(
            {
                "order_id": f"ORD-{i:05d}",
                "order_date": f"2026-{(i % 12) + 1:02d}-{(i % 28) + 1:02d}",
                "region": REGIONS[i % 4],
                "channel": CHANNELS[i % 3],
                "units_sold": units,
                "unit_price": price,
                "revenue": revenue,
                "profit": round(revenue * 0.2, 2),
                "is_high_value": "yes" if revenue >= 300 else "no",
            }
        )
    return rows


@pytest.fixture
def ml_csv_bytes() -> bytes:
    rows = _rows()
    buffer = io.StringIO()
    writer = csv.DictWriter(buffer, fieldnames=list(rows[0].keys()))
    writer.writeheader()
    writer.writerows(rows)
    return buffer.getvalue().encode("utf-8")


@pytest.fixture
def ml_version(settings, ml_csv_bytes):
    return AnalystService(settings).create_dataset("ml_sales.csv", ml_csv_bytes)


@pytest.fixture
def ml(settings) -> MLStudioService:
    return MLStudioService(settings)


def _proposal(ml: MLStudioService, version, **kwargs):
    return ml.propose(version.id, **kwargs)


# -- planning -----------------------------------------------------------


def test_propose_classification_plan(ml, ml_version, column):
    proposal = _proposal(ml, ml_version, target="region", task="classification")
    assert proposal.outcome == "plan"
    plan = proposal.plan
    assert plan is not None
    assert plan.target_column == column(ml_version, "region").id
    assert plan.task == "classification"
    assert plan.split.strategy == "stratified"  # default for a label target
    assert plan.primary_metric == "f1_macro"
    # Leakage columns are withheld and reported up front.
    withheld = " ".join(proposal.withheld)
    assert "order_id" in withheld
    assert "order_date" in withheld


def test_propose_infers_regression_for_a_measure(ml, ml_version):
    proposal = _proposal(ml, ml_version, target="revenue")
    assert proposal.outcome == "plan"
    assert proposal.plan.task == "regression"
    assert proposal.plan.split.strategy == "random"
    assert proposal.plan.primary_metric == "r2"


@pytest.mark.parametrize("target", ["unit", "order"])
def test_ambiguous_target_asks_for_clarification(ml, ml_version, target):
    proposal = _proposal(ml, ml_version, target=target)
    assert proposal.outcome == "clarify"
    assert proposal.question


def test_unknown_target_abstains(ml, ml_version):
    proposal = _proposal(ml, ml_version, target="not_a_column")
    assert proposal.outcome == "abstain"
    assert proposal.reason


def test_temporal_target_abstains(ml, ml_version):
    assert _proposal(ml, ml_version, target="order_date").outcome == "abstain"


def test_unique_identifier_target_abstains(ml, ml_version):
    assert _proposal(ml, ml_version, target="order_id").outcome == "abstain"


# -- training -----------------------------------------------------------


def test_training_classification_end_to_end(ml, ml_version, column):
    submission = ml.submit(ml_version.id, target="region", task="classification")
    assert submission.job is not None
    job = ml.run_job(submission.job.id)
    assert job.state is JobState.SUCCEEDED, job.error

    run = ml.get_run(submission.train_run_id)
    assert run.split is not None
    # 240 rows, none dropped; a 20% holdout is exactly 48 rows.
    assert run.split.train_rows + run.split.test_rows == ROW_COUNT
    assert run.split.test_rows == 48
    assert run.split.strategy == "stratified"
    assert run.dataset_hash == ml_version.content_hash
    assert run.selected is not None

    assert set(run.test_metrics) >= {"accuracy", "f1_macro", "precision_macro", "recall_macro"}
    assert "f1_macro" in run.baseline_metrics  # a score is always shown next to its baseline
    assert run.leaderboard and any(c.selected for c in run.leaderboard)

    # Identifier and temporal columns never enter the feature set.
    assert "order_id" not in run.feature_names
    assert "order_date" not in run.feature_names
    assert any("Withheld from the feature set" in w for w in run.warnings)

    assert run.explanation
    assert "region" in run.explanation          # human target name, not the column id
    assert "beat" in run.explanation            # compares the model to its baseline


def test_training_registers_a_usable_model(ml, ml_version):
    submission = ml.submit(ml_version.id, target="revenue")
    job = ml.run_job(submission.job.id)
    assert job.state is JobState.SUCCEEDED, job.error

    model = ml.store.get_model_for_run(submission.train_run_id)
    assert model is not None
    assert Path(model.pipeline_path).exists()
    assert model.model_card["selected_model"]
    assert model.metrics


def test_time_split_orders_by_time(ml, ml_version):
    proposal = _proposal(
        ml, ml_version, target="region", task="classification", split_strategy="time"
    )
    assert proposal.outcome == "plan"
    submission = ml.submit(ml_version.id, plan=proposal.plan)
    job = ml.run_job(submission.job.id)
    assert job.state is JobState.SUCCEEDED, job.error
    run = ml.get_run(submission.train_run_id)
    assert run.split.ordered_by_time is True
    assert run.split.strategy == "time"


def test_invalid_plan_is_refused(ml, ml_version, column):
    plan = TrainPlan(
        dataset_version=ml_version.id,
        task="classification",
        target_column=column(ml_version, "region").id,
        feature_columns=[column(ml_version, "region").id],  # target cannot be a feature
        primary_metric="not_a_metric",
        split=SplitSpec(strategy="random"),
    )
    with pytest.raises(PlanValidationError):
        ml.submit(ml_version.id, plan=plan)


# -- HTTP surface -------------------------------------------------------


def test_api_training_flow(settings, ml_csv_bytes):
    service = AnalystService(settings)
    ml = MLStudioService(settings)
    client = TestClient(build_app(service=service, ml_service=ml))
    with client as client:
        upload = client.post(
            "/datasets", files={"file": ("ml_sales.csv", ml_csv_bytes, "text/csv")}
        )
        version_id = upload.json()["id"]

        preview = client.post(
            "/training/preview",
            json={"dataset_version": version_id, "target": "region", "task": "classification"},
        )
        assert preview.status_code == 200
        assert preview.json()["outcome"] == "plan"

        submit = client.post(
            "/training",
            json={"dataset_version": version_id, "plan": preview.json()["plan"]},
        )
        assert submit.status_code == 200
        body = submit.json()
        assert body["outcome"] == "job"

        job = client.get(f"/jobs/{body['job_id']}").json()
        assert job["job"]["state"] == "SUCCEEDED"

        training = client.get(f"/trainings/{body['train_run_id']}").json()
        assert training["run"]["selected"] is not None
        assert training["evidence"]["primary_metric"] == "f1_macro"

        models = client.get("/models").json()
        assert len(models["models"]) == 1
        model = models["models"][0]

        sample = {
            "region": "North",
            "channel": "Online",
            "units_sold": 5,
            "unit_price": 100.0,
            "revenue": 500.0,
            "profit": 100.0,
            "is_high_value": "yes",
        }
        row = {name: sample.get(name) for name in model["feature_names"]}
        scored = client.post(f"/models/{model['id']}/predict", json={"rows": [row]})
        assert scored.status_code == 200
        assert scored.json()["predictions"]


def test_api_model_artifact_and_card_can_be_exported(settings, ml_csv_bytes):
    service = AnalystService(settings)
    ml = MLStudioService(settings)
    client = TestClient(build_app(service=service, ml_service=ml))
    with client as client:
        upload = client.post(
            "/datasets", files={"file": ("ml_sales.csv", ml_csv_bytes, "text/csv")}
        )
        version_id = upload.json()["id"]
        preview = client.post(
            "/training/preview",
            json={"dataset_version": version_id, "target": "revenue"},
        )
        submit = client.post(
            "/training",
            json={"dataset_version": version_id, "plan": preview.json()["plan"]},
        ).json()
        client.get(f"/jobs/{submit['job_id']}")
        model_id = client.get("/models").json()["models"][0]["id"]

        card = client.get(f"/models/{model_id}/card")
        assert card.status_code == 200
        body = card.json()
        assert body["target"]
        assert "not evidence of causation" in body["intended_use"]
        assert "attachment" in card.headers["content-disposition"]

        download = client.get(f"/models/{model_id}/download")
        assert download.status_code == 200
        assert len(download.content) > 0
        assert "attachment" in download.headers["content-disposition"]

        missing = client.get("/models/model_missing/download")
        assert missing.status_code == 404
