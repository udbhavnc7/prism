"""The bounded clustering worker.

The feature matrix is produced by one parameterized SQL query run through the
same bounded executor the rest of PRISM uses: a fresh in-memory DuckDB that
holds one immutable dataset version, with external access disabled and memory,
thread, time and output-row caps enforced. Everything the worker reports after
that - the candidate silhouette and inertia, the chosen k, and the per-cluster
centroids - comes out of a deterministic k-means fit over those executed values,
never from a guessed one.

Determinism comes from a fixed seed (42) and a fixed maximum iteration count.
When k is not fixed the worker searches a bounded range and picks the k with the
highest silhouette score, breaking ties towards the smaller k. Centroid
coordinates are mapped back to the original feature units so a cluster can be
read without re-standardizing.
"""

from __future__ import annotations

import math
import uuid
from dataclasses import dataclass
from datetime import datetime, timezone
from typing import Any

from ..compiler import TABLE, CompiledQuery, _Scope, _where_clause
from ..config import Settings
from ..errors import ResourceLimitError
from ..executor import ExecutionResult, execute_compiled
from ..schemas import DatasetVersion
from .schemas import (
    ClusterManifest,
    ClusterPlan,
    ClusterRun,
    ClusterSummary,
    KScore,
    plan_hash,
)

# The fixed seed and iteration count that make a cluster assignment reproducible.
_RANDOM_STATE = 42
_KMEANS_N_INIT = 10


def _now() -> datetime:
    return datetime.now(timezone.utc)


def _f(value: Any) -> float | None:
    if value is None or isinstance(value, bool):
        return None
    if isinstance(value, (int, float)):
        result = float(value)
    else:
        try:
            result = float(value)
        except (TypeError, ValueError):
            return None
    if math.isnan(result) or math.isinf(result):
        return None
    return result


def _round(value: float | None, places: int = 6) -> float | None:
    return None if value is None else round(value, places)


@dataclass
class ClusterOutcome:
    run: ClusterRun


class _Sink:
    """Collects the SQL that produced the feature matrix, for the audit trail."""

    def __init__(self) -> None:
        self.queries: list[str] = []

    def run(
        self,
        parquet_path: str,
        sql: str,
        params: list[Any],
        columns: list[str],
        settings: Settings,
    ) -> ExecutionResult:
        self.queries.append(sql)
        compiled = CompiledQuery(
            sql=sql, params=params, output_columns=columns, operation="cluster"
        )
        return execute_compiled(parquet_path, compiled, settings)


def _library_versions() -> dict[str, str]:
    versions: dict[str, str] = {}
    try:
        import duckdb

        versions["duckdb"] = duckdb.__version__
    except Exception:  # pragma: no cover - defensive
        pass
    try:
        import sklearn

        versions["scikit-learn"] = sklearn.__version__
    except Exception:  # pragma: no cover - defensive
        pass
    try:
        import numpy

        versions["numpy"] = numpy.__version__
    except Exception:  # pragma: no cover - defensive
        pass
    return versions


def _load_features(
    plan: ClusterPlan,
    dv: DatasetVersion,
    scope: _Scope,
    sink: _Sink,
    settings: Settings,
) -> tuple[list[str], list[list[float]], int]:
    """Execute one bounded query into a (names, numeric rows, dropped count) tuple."""
    names = [
        column.name if (column := dv.column(fid)) is not None else fid
        for fid in plan.features
    ]
    select = ", ".join(scope.source(fid) for fid in plan.features)
    where_sql, where_params, _described = _where_clause(plan.filters, scope)

    sql = f"SELECT {select} FROM {TABLE}"
    if where_sql:
        sql += f" WHERE {where_sql}"
    sql += " LIMIT ?"

    result = sink.run(
        dv.parquet_path,
        sql,
        [*where_params, settings.cluster_max_rows],
        names,
        settings,
    )
    position = {name: i for i, name in enumerate(result.columns)}

    matrix: list[list[float]] = []
    dropped = 0
    for row in result.rows:
        values = [_f(row[position[name]]) for name in names]
        if any(value is None for value in values):
            dropped += 1
            continue
        matrix.append([value for value in values if value is not None])
    return names, matrix, dropped


def _silhouette(features: Any, labels: Any) -> float | None:
    """Silhouette score, or None when it is not defined for this partition."""
    from sklearn.metrics import silhouette_score

    distinct = len(set(labels.tolist()))
    if distinct < 2 or distinct >= len(labels):
        return None
    try:
        return float(silhouette_score(features, labels))
    except Exception:  # pragma: no cover - defensive
        return None


def cluster(
    plan: ClusterPlan,
    dv: DatasetVersion,
    settings: Settings,
    *,
    job_id: str,
    run_id: str,
) -> ClusterOutcome:
    """Load the features, choose k, fit k-means, and summarise the clusters."""
    import numpy as np
    from sklearn.cluster import KMeans
    from sklearn.preprocessing import StandardScaler

    scope = _Scope(dv)
    sink = _Sink()
    warnings: list[str] = []
    assumptions: list[str] = [
        "Clusters are descriptive groupings of the selected features after "
        "standardization; they do not imply causation and are sensitive to "
        "feature choice and scaling."
    ]

    # -- 1. execute the feature matrix ----------------------------------
    feature_names, matrix, rows_dropped = _load_features(plan, dv, scope, sink, settings)
    rows_used = len(matrix)
    if rows_dropped:
        assumptions.append(
            f"{rows_dropped:,} row(s) with a missing or invalid value in any selected "
            "feature were dropped before clustering."
        )
    else:
        assumptions.append(
            "Every loaded row had a complete, finite value in all selected features."
        )

    if rows_used < 2 or rows_used < settings.cluster_min_clusters:
        raise ResourceLimitError(
            f"Only {rows_used:,} row(s) with complete feature values were available; "
            f"clustering needs at least {settings.cluster_min_clusters:,} rows."
        )

    features = np.asarray(matrix, dtype=float)
    scaler = StandardScaler()
    scaled = scaler.fit_transform(features)

    # -- 2. choose k -----------------------------------------------------
    k_candidates: list[KScore] = []
    if plan.n_clusters is not None:
        k = plan.n_clusters
        k_selected_by = "fixed"
    else:
        k_selected_by = "silhouette"
        best_k: int | None = None
        best_silhouette: float | None = None
        upper = min(settings.cluster_max_clusters, rows_used - 1)
        for candidate in range(settings.cluster_min_clusters, upper + 1):
            model = KMeans(
                n_clusters=candidate,
                n_init=_KMEANS_N_INIT,
                max_iter=settings.cluster_max_iters,
                random_state=_RANDOM_STATE,
            )
            labels = model.fit_predict(scaled)
            inertia = float(model.inertia_)
            score = _silhouette(scaled, labels)
            k_candidates.append(
                KScore(k=candidate, silhouette=_round(score), inertia=_round(inertia) or 0.0)
            )
            # Ties go to the smaller k: only a strictly higher score replaces.
            if score is not None and (best_silhouette is None or score > best_silhouette):
                best_silhouette = score
                best_k = candidate
        if best_k is None:
            best_k = settings.cluster_min_clusters
            warnings.append(
                "No candidate k produced a silhouette score; the smallest k was used."
            )
        k = best_k

    # -- 3. fit the final model -----------------------------------------
    model = KMeans(
        n_clusters=k,
        n_init=_KMEANS_N_INIT,
        max_iter=settings.cluster_max_iters,
        random_state=_RANDOM_STATE,
    )
    labels = model.fit_predict(scaled)
    inertia = float(model.inertia_)
    silhouette = _silhouette(scaled, labels)

    centers = scaler.inverse_transform(model.cluster_centers_)
    clusters: list[ClusterSummary] = []
    for index in range(k):
        size = int((labels == index).sum())
        centroids = {
            fid: _round(float(centers[index][j])) or 0.0
            for j, fid in enumerate(plan.features)
        }
        clusters.append(
            ClusterSummary(
                cluster=index,
                size=size,
                share=_round(size / rows_used) or 0.0,
                centroids=centroids,
            )
        )

    manifest = ClusterManifest(
        features=plan.features,
        feature_names=feature_names,
        k=k,
        k_selected_by=k_selected_by,
        silhouette=_round(silhouette),
        inertia=_round(inertia) or 0.0,
        rows_used=rows_used,
        rows_dropped=rows_dropped,
        assumptions=assumptions,
        warnings=warnings,
    )

    from .narrate import explain_clusters

    run = ClusterRun(
        id=run_id,
        job_id=job_id,
        dataset_version=dv.id,
        dataset_hash=dv.content_hash,
        plan=plan,
        plan_hash=plan_hash(plan),
        features=plan.features,
        feature_names=feature_names,
        k=k,
        clusters=clusters,
        k_candidates=k_candidates,
        silhouette=_round(silhouette),
        inertia=_round(inertia) or 0.0,
        manifest=manifest,
        queries=sink.queries,
        warnings=warnings,
        explanation=explain_clusters(manifest, clusters),
        library_versions=_library_versions(),
        created_at=_now(),
    )
    return ClusterOutcome(run=run)
