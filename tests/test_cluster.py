"""Deterministic k-means clustering: propose -> validate -> cluster.

The fixture builds a small, fully known dataset of three well-separated blobs
of 15 rows each, with a jitter the test controls:

    blob a: x ~ 0,   y ~ 0      (15 rows)
    blob b: x ~ 100, y ~ 100    (15 rows)
    blob c: x ~ 0,   y ~ 100    (15 rows)

The jitter is symmetric around zero and shared between blobs, so each blob's
centroid is exactly (0, 0), (100, 100) and (0, 100). Because the blobs are far
apart relative to the jitter, k-means recovers them exactly and the silhouette
score peaks at k = 3 - every expected number below is derived by hand rather
than by the code under test.
"""

from __future__ import annotations

import csv
import io

import pytest

from prism.cluster.service import ClusterService
from prism.schemas import JobState
from prism.service import AnalystService

# A symmetric ±0.1 jitter, shared across blobs so x and y stay non-unique and
# the mean of every blob stays exactly at its centre.
_JITTER = [round(-0.1 + 0.2 * i / 14, 4) for i in range(15)]


def _blob_rows() -> list[dict]:
    rows: list[dict] = []
    for jitter in _JITTER:
        rows.append({"x": round(0.0 + jitter, 4), "y": round(0.0 + jitter, 4), "label": "a"})
        rows.append({"x": round(100.0 + jitter, 4), "y": round(100.0 + jitter, 4), "label": "b"})
        rows.append({"x": round(0.0 + jitter, 4), "y": round(100.0 + jitter, 4), "label": "c"})
    return rows


def _csv_bytes(rows: list[dict]) -> bytes:
    buffer = io.StringIO()
    writer = csv.DictWriter(buffer, fieldnames=list(rows[0].keys()))
    writer.writeheader()
    writer.writerows(rows)
    return buffer.getvalue().encode("utf-8")


@pytest.fixture
def blob_version(settings):
    return AnalystService(settings).create_dataset("blobs.csv", _csv_bytes(_blob_rows()))


@pytest.fixture
def clusters(settings) -> ClusterService:
    return ClusterService(settings)


def _plan_for(clusters: ClusterService, dv, **overrides):
    proposal = clusters.propose(dv.id)
    assert proposal.plan is not None
    return proposal.plan.model_copy(update=overrides)


# -- planning -----------------------------------------------------------


def test_propose_selects_the_numeric_features(clusters, blob_version, column):
    proposal = clusters.propose(blob_version.id)
    assert proposal.outcome == "plan"
    plan = proposal.plan
    assert plan is not None
    assert set(plan.features) == {
        column(blob_version, "x").id,
        column(blob_version, "y").id,
    }
    # The string column is never chosen as a feature.
    assert column(blob_version, "label").id not in plan.features
    assert proposal.auto_decisions  # automatic choices are explained


def test_propose_abstains_without_a_numeric_column(settings):
    rows = [{"name": f"item-{i:03d}", "category": f"c{i % 3}"} for i in range(40)]
    dv = AnalystService(settings).create_dataset("strings.csv", _csv_bytes(rows))
    proposal = ClusterService(settings).propose(dv.id)
    assert proposal.outcome == "abstain"
    assert proposal.reason


# -- validation ---------------------------------------------------------


def test_validate_rejects_an_unknown_feature(clusters, blob_version):
    plan = _plan_for(clusters, blob_version, features=["col_does_not_exist"])
    _, issues = clusters.validate(blob_version.id, plan)
    assert any(i.is_error and i.code == "UNKNOWN_FEATURE" for i in issues)


def test_validate_rejects_a_non_numeric_feature(clusters, blob_version, column):
    label_id = column(blob_version, "label").id
    plan = _plan_for(clusters, blob_version, features=[label_id])
    _, issues = clusters.validate(blob_version.id, plan)
    assert any(i.is_error and i.code == "FEATURE_NOT_NUMERIC" for i in issues)


def test_validate_rejects_out_of_range_n_clusters(clusters, blob_version):
    for bad in (1, 99):
        plan = _plan_for(clusters, blob_version, n_clusters=bad)
        _, issues = clusters.validate(blob_version.id, plan)
        assert any(i.is_error and i.code == "INVALID_N_CLUSTERS" for i in issues)


def test_validate_accepts_the_proposed_plan(clusters, blob_version):
    plan = _plan_for(clusters, blob_version)
    _, issues = clusters.validate(blob_version.id, plan)
    assert not [i for i in issues if i.is_error]


# -- clustering ---------------------------------------------------------


def _run(clusters: ClusterService, submission):
    assert submission.job is not None
    job = clusters.run_job(submission.job.id)
    assert job.state is JobState.SUCCEEDED, job.error
    return clusters.get_run(submission.cluster_run_id)


def test_end_to_end_clustering_chooses_three_clusters(clusters, blob_version, column):
    run = _run(clusters, clusters.submit(blob_version.id))

    assert run.k == 3
    assert run.manifest is not None
    assert run.manifest.k_selected_by == "silhouette"
    # Three well-separated blobs of 15 rows each.
    assert sorted(c.size for c in run.clusters) == [15, 15, 15]
    assert all(c.share == pytest.approx(1 / 3, abs=1e-6) for c in run.clusters)

    x_id = column(blob_version, "x").id
    y_id = column(blob_version, "y").id
    centres = sorted((c.centroids[x_id], c.centroids[y_id]) for c in run.clusters)
    expected = sorted([(0.0, 0.0), (0.0, 100.0), (100.0, 100.0)])
    for (cx, cy), (ex, ey) in zip(centres, expected):
        assert cx == pytest.approx(ex, abs=0.5)
        assert cy == pytest.approx(ey, abs=0.5)

    # The SQL that produced the feature matrix is recorded for auditability.
    assert run.queries and all("SELECT" in q.upper() for q in run.queries)
    # The run reports the library versions that produced the numbers.
    assert "scikit-learn" in run.library_versions


def test_fixed_k_path_uses_the_requested_cluster_count(clusters, blob_version):
    run = _run(clusters, clusters.submit(blob_version.id, n_clusters=2))
    assert run.k == 2
    assert run.manifest is not None
    assert run.manifest.k_selected_by == "fixed"
    assert run.k_candidates == []
    assert len(run.clusters) == 2
