"""Metadata persistence.

SQLite holds the metadata (datasets, versions, jobs, analyses) and the result
artifacts themselves. Execution artifacts are small because every result is
row-capped, so keeping them in the same store keeps provenance simple: an
analysis and the evidence it cites are written together.
"""

from __future__ import annotations

import json
import sqlite3
import threading
from datetime import datetime, timezone
from pathlib import Path
from typing import TYPE_CHECKING

from .errors import MetricConflict
from .schemas import MetricDefinition, AnalysisRun, DatasetVersion, Job, ResultArtifact

if TYPE_CHECKING:  # avoids a store <-> ml import cycle at runtime
    from .anomaly.schemas import AnomalyRun
    from .cluster.schemas import ClusterRun
    from .dashboard.schemas import Dashboard
    from .forecast.schemas import ForecastRun
    from .insights.schemas import InsightRun
    from .ml.schemas import ModelVersion, TrainRun
    from .multitable.schemas import JoinRun
    from .scenario.schemas import ScenarioRun


def _utcnow() -> str:
    return datetime.now(timezone.utc).isoformat()


class Store:
    def __init__(self, db_path: Path) -> None:
        db_path.parent.mkdir(parents=True, exist_ok=True)
        self._lock = threading.RLock()
        self._conn = sqlite3.connect(str(db_path), check_same_thread=False)
        self._conn.row_factory = sqlite3.Row
        self._conn.execute("PRAGMA journal_mode=WAL")
        self._conn.execute("PRAGMA busy_timeout=5000")
        self._init_schema()

    def _init_schema(self) -> None:
        with self._lock, self._conn:
            self._conn.executescript(
                """
                CREATE TABLE IF NOT EXISTS datasets (
                    dataset_id   TEXT PRIMARY KEY,
                    name         TEXT NOT NULL,
                    owner        TEXT NOT NULL DEFAULT 'local',
                    created_at   TEXT NOT NULL
                );
                CREATE TABLE IF NOT EXISTS dataset_versions (
                    version_id   TEXT PRIMARY KEY,
                    dataset_id   TEXT NOT NULL,
                    version      INTEGER NOT NULL,
                    payload      TEXT NOT NULL,
                    created_at   TEXT NOT NULL
                );
                CREATE INDEX IF NOT EXISTS idx_versions_dataset
                    ON dataset_versions(dataset_id, version);
                CREATE TABLE IF NOT EXISTS investigations (
                    id INTEGER PRIMARY KEY, dataset TEXT NOT NULL, replay TEXT NOT NULL,
                    title TEXT NOT NULL, payload TEXT NOT NULL
                );
                CREATE INDEX IF NOT EXISTS idx_investigations_replay ON investigations(replay,id);
                CREATE TABLE IF NOT EXISTS refresh_policies (
                    dataset TEXT PRIMARY KEY, policy TEXT NOT NULL, due REAL, token TEXT, lease REAL
                );
                CREATE TABLE IF NOT EXISTS refresh_runs (
                    id INTEGER PRIMARY KEY, dataset TEXT NOT NULL, payload TEXT NOT NULL
                );
                CREATE INDEX IF NOT EXISTS idx_refresh_history ON refresh_runs(dataset,id);
                CREATE TABLE IF NOT EXISTS jobs (
                    job_id       TEXT PRIMARY KEY,
                    kind         TEXT NOT NULL,
                    state        TEXT NOT NULL,
                    payload      TEXT NOT NULL,
                    created_at   TEXT NOT NULL
                );
                CREATE TABLE IF NOT EXISTS metric_definitions (
                    owner TEXT NOT NULL, metric_id TEXT NOT NULL, revision INTEGER NOT NULL,
                    payload TEXT NOT NULL, PRIMARY KEY (owner, metric_id, revision)
                );
                CREATE TABLE IF NOT EXISTS analyses (
                    analysis_id  TEXT PRIMARY KEY,
                    job_id       TEXT NOT NULL,
                    payload      TEXT NOT NULL,
                    created_at   TEXT NOT NULL
                );
                CREATE TABLE IF NOT EXISTS results (
                    result_id    TEXT PRIMARY KEY,
                    analysis_id  TEXT NOT NULL,
                    payload      TEXT NOT NULL,
                    created_at   TEXT NOT NULL
                );
                CREATE INDEX IF NOT EXISTS idx_results_analysis ON results(analysis_id);
                CREATE TABLE IF NOT EXISTS version_counters (
                    dataset_id TEXT PRIMARY KEY, last_version INTEGER NOT NULL
                );
                CREATE TABLE IF NOT EXISTS train_runs (
                    train_run_id TEXT PRIMARY KEY,
                    job_id       TEXT NOT NULL,
                    dataset_version TEXT NOT NULL,
                    payload      TEXT NOT NULL,
                    created_at   TEXT NOT NULL
                );
                CREATE TABLE IF NOT EXISTS models (
                    model_id     TEXT PRIMARY KEY,
                    train_run_id TEXT NOT NULL,
                    dataset_version TEXT NOT NULL,
                    payload      TEXT NOT NULL,
                    created_at   TEXT NOT NULL
                );
                CREATE TABLE IF NOT EXISTS insight_runs (
                    insight_run_id TEXT PRIMARY KEY,
                    job_id       TEXT NOT NULL,
                    dataset_version TEXT NOT NULL,
                    payload      TEXT NOT NULL,
                    created_at   TEXT NOT NULL
                );
                CREATE TABLE IF NOT EXISTS forecast_runs (
                    forecast_run_id TEXT PRIMARY KEY,
                    job_id       TEXT NOT NULL,
                    dataset_version TEXT NOT NULL,
                    payload      TEXT NOT NULL,
                    created_at   TEXT NOT NULL
                );
                CREATE TABLE IF NOT EXISTS anomaly_runs (
                    anomaly_run_id TEXT PRIMARY KEY,
                    job_id       TEXT NOT NULL,
                    dataset_version TEXT NOT NULL,
                    payload      TEXT NOT NULL,
                    created_at   TEXT NOT NULL
                );
                CREATE TABLE IF NOT EXISTS cluster_runs (
                    cluster_run_id TEXT PRIMARY KEY,
                    job_id       TEXT NOT NULL,
                    dataset_version TEXT NOT NULL,
                    payload      TEXT NOT NULL,
                    created_at   TEXT NOT NULL
                );
                CREATE TABLE IF NOT EXISTS scenario_runs (
                    scenario_run_id TEXT PRIMARY KEY,
                    job_id       TEXT NOT NULL,
                    dataset_version TEXT NOT NULL,
                    payload      TEXT NOT NULL,
                    created_at   TEXT NOT NULL
                );
                CREATE TABLE IF NOT EXISTS join_runs (
                    join_run_id  TEXT PRIMARY KEY,
                    job_id       TEXT NOT NULL,
                    dataset_version TEXT NOT NULL,
                    payload      TEXT NOT NULL,
                    created_at   TEXT NOT NULL
                );
                CREATE TABLE IF NOT EXISTS dashboards (
                    dashboard_id TEXT PRIMARY KEY,
                    name         TEXT NOT NULL,
                    payload      TEXT NOT NULL,
                    created_at   TEXT NOT NULL
                );
                """
            )
            cols = {
                row["name"]
                for row in self._conn.execute("PRAGMA table_info(datasets)").fetchall()
            }
            if "owner" not in cols:
                self._conn.execute(
                    "ALTER TABLE datasets ADD COLUMN owner TEXT NOT NULL DEFAULT 'local'"
                )

    def recover_stale_jobs(self) -> int:
        """Mark interrupted RUNNING jobs as FAILED on startup without silent retry."""
        from .schemas import JobState

        recovered = 0
        with self._lock, self._conn:
            rows = self._conn.execute(
                "SELECT payload FROM jobs WHERE state = ?", (JobState.RUNNING.value,)
            ).fetchall()
            now = datetime.now(timezone.utc)
            for row in rows:
                job = Job.model_validate_json(row["payload"])
                updated = job.model_copy(
                    update={
                        "state": JobState.FAILED,
                        "stage": "worker_interrupted",
                        "error": (
                            "Worker stopped before this job completed. Submit a new run "
                            "rather than silently retrying."
                        ),
                        "finished_at": now,
                    }
                )
                self._conn.execute(
                    "UPDATE jobs SET state = ?, payload = ? WHERE job_id = ?",
                    (updated.state.value, updated.model_dump_json(), updated.id),
                )
                recovered += 1
        return recovered

    def close(self) -> None:
        with self._lock:
            self._conn.close()

    def save_metric(self, owner: str, metric: MetricDefinition) -> None:
        # An optimistic revision and the unique key keep concurrent edits from overwriting history.
        with self._lock, self._conn:
            try:
                self._conn.execute("INSERT INTO metric_definitions VALUES (?, ?, ?, ?)",
                                   (owner, metric.id, metric.revision, metric.model_dump_json()))
            except sqlite3.IntegrityError as error:
                raise MetricConflict("This metric already exists or has a newer revision. Reload its definition.") from error

    def get_metric(self, owner: str, metric_id: str, revision: int) -> MetricDefinition | None:
        with self._lock:
            row = self._conn.execute(
                "SELECT payload FROM metric_definitions WHERE owner=? AND metric_id=? AND revision=?",
                (owner, metric_id, revision)).fetchone()
        return MetricDefinition.model_validate_json(row["payload"]) if row else None

    def list_metric_revisions(self, owner: str, metric_id: str) -> list[MetricDefinition]:
        with self._lock:
            rows = self._conn.execute(
                "SELECT payload FROM metric_definitions WHERE owner=? AND metric_id=? ORDER BY revision DESC",
                (owner, metric_id),
            ).fetchall()
        return [MetricDefinition.model_validate_json(row["payload"]) for row in rows]

    def latest_metrics(self, owner: str) -> list[MetricDefinition]:
        with self._lock:
            rows = self._conn.execute("""
                SELECT m.payload FROM metric_definitions m
                JOIN (SELECT metric_id, MAX(revision) AS rev FROM metric_definitions
                      WHERE owner=? GROUP BY metric_id) latest
                  ON latest.metric_id=m.metric_id AND latest.rev=m.revision
                WHERE m.owner=? ORDER BY m.metric_id
            """, (owner, owner)).fetchall()
        return [MetricDefinition.model_validate_json(row["payload"]) for row in rows]

    # -- datasets --------------------------------------------------------

    def save_dataset(self, dataset_id: str, name: str, owner: str = "local") -> None:
        with self._lock, self._conn:
            self._conn.execute(
                "INSERT OR IGNORE INTO datasets(dataset_id, name, owner, created_at) VALUES (?,?,?,?)",
                (dataset_id, name, owner, _utcnow()),
            )

    def get_dataset_owner(self, dataset_id: str) -> str | None:
        with self._lock:
            row = self._conn.execute(
                "SELECT owner FROM datasets WHERE dataset_id = ?", (dataset_id,)
            ).fetchone()
        return str(row["owner"]) if row else None

    def save_version(self, dv: DatasetVersion) -> None:
        with self._lock, self._conn:
            self._conn.execute(
                "INSERT INTO dataset_versions"
                "(version_id, dataset_id, version, payload, created_at) VALUES (?,?,?,?,?)",
                (dv.id, dv.dataset_id, dv.version, dv.model_dump_json(), dv.created_at.isoformat()),
            )

    def get_version(self, version_id: str) -> DatasetVersion | None:
        with self._lock:
            row = self._conn.execute(
                "SELECT payload FROM dataset_versions WHERE version_id = ?", (version_id,)
            ).fetchone()
        return DatasetVersion.model_validate_json(row["payload"]) if row else None

    def next_version_number(self, dataset_id: str) -> int:
        # Reserve the number before writing files, including across separate workers.
        with self._lock, self._conn:
            row = self._conn.execute("""
                INSERT INTO version_counters(dataset_id, last_version)
                SELECT ?, COALESCE(MAX(version), 0) + 1 FROM dataset_versions WHERE dataset_id = ?
                ON CONFLICT(dataset_id) DO UPDATE SET last_version =
                    MAX(version_counters.last_version + 1, excluded.last_version)
                RETURNING last_version
            """, (dataset_id, dataset_id)).fetchone()
        return int(row[0])

    def latest_version(self, dataset_id: str) -> DatasetVersion | None:
        with self._lock:
            row = self._conn.execute(
                "SELECT payload FROM dataset_versions WHERE dataset_id = ? "
                "ORDER BY version DESC LIMIT 1",
                (dataset_id,),
            ).fetchone()
        return DatasetVersion.model_validate_json(row["payload"]) if row else None

    def list_versions(self, dataset_id: str) -> list[DatasetVersion]:
        with self._lock:
            rows = self._conn.execute(
                "SELECT payload FROM dataset_versions WHERE dataset_id = ? ORDER BY version",
                (dataset_id,),
            ).fetchall()
        return [DatasetVersion.model_validate_json(r["payload"]) for r in rows]

    def list_datasets(self, owner: str | None = None) -> list[dict]:
        with self._lock:
            if owner is not None:
                rows = self._conn.execute(
                    """
                    SELECT d.dataset_id, d.name, d.owner, d.created_at,
                           COUNT(v.version_id) AS version_count,
                           COALESCE(MAX(v.version), 0) AS latest_version
                    FROM datasets d
                    LEFT JOIN dataset_versions v ON v.dataset_id = d.dataset_id
                    WHERE d.owner = ?
                    GROUP BY d.dataset_id
                    ORDER BY d.created_at DESC
                    """,
                    (owner,),
                ).fetchall()
            else:
                rows = self._conn.execute(
                    """
                    SELECT d.dataset_id, d.name, d.owner, d.created_at,
                           COUNT(v.version_id) AS version_count,
                           COALESCE(MAX(v.version), 0) AS latest_version
                    FROM datasets d
                    LEFT JOIN dataset_versions v ON v.dataset_id = d.dataset_id
                    GROUP BY d.dataset_id
                    ORDER BY d.created_at DESC
                    """
                ).fetchall()
        return [dict(r) for r in rows]

    # -- jobs ------------------------------------------------------------

    def save_job(self, job: Job) -> None:
        with self._lock, self._conn:
            self._conn.execute(
                "INSERT OR REPLACE INTO jobs(job_id, kind, state, payload, created_at) "
                "VALUES (?,?,?,?,?)",
                (job.id, job.kind, job.state.value, job.model_dump_json(), job.created_at.isoformat()),
            )

    def get_job(self, job_id: str) -> Job | None:
        with self._lock:
            row = self._conn.execute(
                "SELECT payload FROM jobs WHERE job_id = ?", (job_id,)
            ).fetchone()
        return Job.model_validate_json(row["payload"]) if row else None

    def list_jobs(self, limit: int = 50) -> list[Job]:
        with self._lock:
            rows = self._conn.execute(
                "SELECT payload FROM jobs ORDER BY created_at DESC LIMIT ?", (limit,)
            ).fetchall()
        return [Job.model_validate_json(r["payload"]) for r in rows]

    # -- analyses / results ----------------------------------------------

    def save_investigation(self, dataset, replay, title, payload):
        with self._lock, self._conn:
            return self._conn.execute("INSERT INTO investigations(dataset,replay,title,payload) VALUES(?,?,?,?)",
                                      (dataset, replay, title, json.dumps(payload))).lastrowid

    def investigations(self, replay):
        with self._lock:
            return [dict(row) for row in self._conn.execute(
                "SELECT id,title FROM investigations WHERE replay=? ORDER BY id DESC", (replay,))]

    def investigation(self, replay, report):
        with self._lock:
            row = self._conn.execute("SELECT payload FROM investigations WHERE replay=? AND id=?", (replay, report)).fetchone()
        return json.loads(row[0]) if row else None

    def save_analysis(self, run: AnalysisRun) -> None:
        with self._lock, self._conn:
            self._conn.execute(
                "INSERT OR REPLACE INTO analyses(analysis_id, job_id, payload, created_at) "
                "VALUES (?,?,?,?)",
                (run.id, run.job_id, run.model_dump_json(), run.created_at.isoformat()),
            )

    def saved_analyses(self, owner: str, offset: int, limit: int) -> list[dict]:
        with self._lock:
            rows = self._conn.execute("""
                SELECT a.analysis_id AS id, d.dataset_id, d.name AS dataset_name,
                       v.version, v.version_id, a.created_at,
                       COALESCE(json_extract(a.payload, '$.source_question'),
                                json_extract(a.payload, '$.chart.title'), a.analysis_id) AS title,
                       json_extract(a.payload, '$.replay_of') AS replay_of
                FROM analyses a
                JOIN jobs j ON j.job_id = a.job_id AND j.state = 'SUCCEEDED'
                JOIN dataset_versions v ON v.version_id = json_extract(a.payload, '$.dataset_version')
                JOIN datasets d ON d.dataset_id = v.dataset_id
                WHERE d.owner = ? AND EXISTS (SELECT 1 FROM results r WHERE r.analysis_id = a.analysis_id)
                ORDER BY a.created_at DESC, a.analysis_id DESC LIMIT ? OFFSET ?
            """, (owner, limit, offset)).fetchall()
        return [dict(row) for row in rows]

    def get_analysis(self, analysis_id: str) -> AnalysisRun | None:
        with self._lock:
            row = self._conn.execute(
                "SELECT payload FROM analyses WHERE analysis_id = ?", (analysis_id,)
            ).fetchone()
        return AnalysisRun.model_validate_json(row["payload"]) if row else None

    def save_result(self, artifact: ResultArtifact) -> None:
        with self._lock, self._conn:
            self._conn.execute(
                "INSERT OR REPLACE INTO results(result_id, analysis_id, payload, created_at) "
                "VALUES (?,?,?,?)",
                (
                    artifact.id,
                    artifact.analysis_id,
                    artifact.model_dump_json(),
                    artifact.created_at.isoformat(),
                ),
            )

    def get_result(self, result_id: str) -> ResultArtifact | None:
        with self._lock:
            row = self._conn.execute(
                "SELECT payload FROM results WHERE result_id = ?", (result_id,)
            ).fetchone()
        return ResultArtifact.model_validate_json(row["payload"]) if row else None

    def get_result_for_analysis(self, analysis_id: str) -> ResultArtifact | None:
        with self._lock:
            row = self._conn.execute(
                "SELECT payload FROM results WHERE analysis_id = ? ORDER BY created_at DESC LIMIT 1",
                (analysis_id,),
            ).fetchone()
        return ResultArtifact.model_validate_json(row["payload"]) if row else None

    # -- training / models ----------------------------------------------

    def save_train_run(self, run: TrainRun) -> None:
        with self._lock, self._conn:
            self._conn.execute(
                "INSERT OR REPLACE INTO train_runs"
                "(train_run_id, job_id, dataset_version, payload, created_at) VALUES (?,?,?,?,?)",
                (
                    run.id,
                    run.job_id,
                    run.dataset_version,
                    run.model_dump_json(),
                    run.created_at.isoformat(),
                ),
            )

    def get_train_run(self, run_id: str) -> TrainRun | None:
        from .ml.schemas import TrainRun

        with self._lock:
            row = self._conn.execute(
                "SELECT payload FROM train_runs WHERE train_run_id = ?", (run_id,)
            ).fetchone()
        return TrainRun.model_validate_json(row["payload"]) if row else None

    def list_train_runs(self, limit: int = 50) -> list[TrainRun]:
        from .ml.schemas import TrainRun

        with self._lock:
            rows = self._conn.execute(
                "SELECT payload FROM train_runs ORDER BY created_at DESC LIMIT ?", (limit,)
            ).fetchall()
        return [TrainRun.model_validate_json(r["payload"]) for r in rows]

    def save_model(self, model: ModelVersion) -> None:
        with self._lock, self._conn:
            self._conn.execute(
                "INSERT OR REPLACE INTO models"
                "(model_id, train_run_id, dataset_version, payload, created_at) VALUES (?,?,?,?,?)",
                (
                    model.id,
                    model.train_run_id,
                    model.dataset_version,
                    model.model_dump_json(),
                    model.created_at.isoformat(),
                ),
            )

    def get_model(self, model_id: str) -> ModelVersion | None:
        from .ml.schemas import ModelVersion

        with self._lock:
            row = self._conn.execute(
                "SELECT payload FROM models WHERE model_id = ?", (model_id,)
            ).fetchone()
        return ModelVersion.model_validate_json(row["payload"]) if row else None

    def get_model_for_run(self, run_id: str) -> ModelVersion | None:
        from .ml.schemas import ModelVersion

        with self._lock:
            row = self._conn.execute(
                "SELECT payload FROM models WHERE train_run_id = ? "
                "ORDER BY created_at DESC LIMIT 1",
                (run_id,),
            ).fetchone()
        return ModelVersion.model_validate_json(row["payload"]) if row else None

    def list_models(self, limit: int = 50) -> list[ModelVersion]:
        from .ml.schemas import ModelVersion

        with self._lock:
            rows = self._conn.execute(
                "SELECT payload FROM models ORDER BY created_at DESC LIMIT ?", (limit,)
            ).fetchall()
        return [ModelVersion.model_validate_json(r["payload"]) for r in rows]

    # -- insight runs ----------------------------------------------------

    def save_insight_run(self, run: InsightRun) -> None:
        with self._lock, self._conn:
            self._conn.execute(
                "INSERT OR REPLACE INTO insight_runs"
                "(insight_run_id, job_id, dataset_version, payload, created_at) "
                "VALUES (?,?,?,?,?)",
                (
                    run.id,
                    run.job_id,
                    run.dataset_version,
                    run.model_dump_json(),
                    run.created_at.isoformat(),
                ),
            )

    def get_insight_run(self, run_id: str) -> InsightRun | None:
        from .insights.schemas import InsightRun

        with self._lock:
            row = self._conn.execute(
                "SELECT payload FROM insight_runs WHERE insight_run_id = ?", (run_id,)
            ).fetchone()
        return InsightRun.model_validate_json(row["payload"]) if row else None

    def list_insight_runs(self, limit: int = 50) -> list[InsightRun]:
        from .insights.schemas import InsightRun

        with self._lock:
            rows = self._conn.execute(
                "SELECT payload FROM insight_runs ORDER BY created_at DESC LIMIT ?",
                (limit,),
            ).fetchall()
        return [InsightRun.model_validate_json(r["payload"]) for r in rows]

    # -- forecast runs ---------------------------------------------------

    def save_forecast_run(self, run: ForecastRun) -> None:
        with self._lock, self._conn:
            self._conn.execute(
                "INSERT OR REPLACE INTO forecast_runs"
                "(forecast_run_id, job_id, dataset_version, payload, created_at) "
                "VALUES (?,?,?,?,?)",
                (
                    run.id,
                    run.job_id,
                    run.dataset_version,
                    run.model_dump_json(),
                    run.created_at.isoformat(),
                ),
            )

    def get_forecast_run(self, run_id: str) -> ForecastRun | None:
        from .forecast.schemas import ForecastRun

        with self._lock:
            row = self._conn.execute(
                "SELECT payload FROM forecast_runs WHERE forecast_run_id = ?", (run_id,)
            ).fetchone()
        return ForecastRun.model_validate_json(row["payload"]) if row else None

    def list_forecast_runs(self, limit: int = 50) -> list[ForecastRun]:
        from .forecast.schemas import ForecastRun

        with self._lock:
            rows = self._conn.execute(
                "SELECT payload FROM forecast_runs ORDER BY created_at DESC LIMIT ?",
                (limit,),
            ).fetchall()
        return [ForecastRun.model_validate_json(r["payload"]) for r in rows]

    # -- other run types (anomaly / cluster / scenario / join) -----------
    #
    # These share the run-table shape: an id, a job id, the dataset version and
    # a JSON payload. They are written and read the same way, so the accessors
    # below follow one template rather than four subtly different ones.

    def _save_run(self, table: str, id_column: str, run) -> None:
        with self._lock, self._conn:
            self._conn.execute(
                f"INSERT OR REPLACE INTO {table}"
                f"({id_column}, job_id, dataset_version, payload, created_at) "
                "VALUES (?,?,?,?,?)",
                (
                    run.id,
                    run.job_id,
                    run.dataset_version,
                    run.model_dump_json(),
                    run.created_at.isoformat(),
                ),
            )

    def _get_run(self, table: str, id_column: str, run_id: str, model):
        with self._lock:
            row = self._conn.execute(
                f"SELECT payload FROM {table} WHERE {id_column} = ?", (run_id,)
            ).fetchone()
        return model.model_validate_json(row["payload"]) if row else None

    def _list_runs(self, table: str, limit: int, model):
        with self._lock:
            rows = self._conn.execute(
                f"SELECT payload FROM {table} ORDER BY created_at DESC LIMIT ?", (limit,)
            ).fetchall()
        return [model.model_validate_json(r["payload"]) for r in rows]

    def save_anomaly_run(self, run: AnomalyRun) -> None:
        self._save_run("anomaly_runs", "anomaly_run_id", run)

    def get_anomaly_run(self, run_id: str) -> AnomalyRun | None:
        from .anomaly.schemas import AnomalyRun

        return self._get_run("anomaly_runs", "anomaly_run_id", run_id, AnomalyRun)

    def list_anomaly_runs(self, limit: int = 50) -> list[AnomalyRun]:
        from .anomaly.schemas import AnomalyRun

        return self._list_runs("anomaly_runs", limit, AnomalyRun)

    def save_cluster_run(self, run: ClusterRun) -> None:
        self._save_run("cluster_runs", "cluster_run_id", run)

    def get_cluster_run(self, run_id: str) -> ClusterRun | None:
        from .cluster.schemas import ClusterRun

        return self._get_run("cluster_runs", "cluster_run_id", run_id, ClusterRun)

    def list_cluster_runs(self, limit: int = 50) -> list[ClusterRun]:
        from .cluster.schemas import ClusterRun

        return self._list_runs("cluster_runs", limit, ClusterRun)

    def save_scenario_run(self, run: ScenarioRun) -> None:
        self._save_run("scenario_runs", "scenario_run_id", run)

    def get_scenario_run(self, run_id: str) -> ScenarioRun | None:
        from .scenario.schemas import ScenarioRun

        return self._get_run("scenario_runs", "scenario_run_id", run_id, ScenarioRun)

    def list_scenario_runs(self, limit: int = 50) -> list[ScenarioRun]:
        from .scenario.schemas import ScenarioRun

        return self._list_runs("scenario_runs", limit, ScenarioRun)

    def save_join_run(self, run: JoinRun) -> None:
        self._save_run("join_runs", "join_run_id", run)

    def get_join_run(self, run_id: str) -> JoinRun | None:
        from .multitable.schemas import JoinRun

        return self._get_run("join_runs", "join_run_id", run_id, JoinRun)

    def list_join_runs(self, limit: int = 50) -> list[JoinRun]:
        from .multitable.schemas import JoinRun

        return self._list_runs("join_runs", limit, JoinRun)

    # -- dashboards ------------------------------------------------------

    def save_dashboard(self, dashboard: Dashboard) -> None:
        with self._lock, self._conn:
            self._conn.execute(
                "INSERT OR REPLACE INTO dashboards"
                "(dashboard_id, name, payload, created_at) VALUES (?,?,?,?)",
                (
                    dashboard.id,
                    dashboard.name,
                    dashboard.model_dump_json(),
                    dashboard.created_at.isoformat(),
                ),
            )

    def get_dashboard(self, dashboard_id: str) -> Dashboard | None:
        from .dashboard.schemas import Dashboard

        with self._lock:
            row = self._conn.execute(
                "SELECT payload FROM dashboards WHERE dashboard_id = ?", (dashboard_id,)
            ).fetchone()
        return Dashboard.model_validate_json(row["payload"]) if row else None

    def list_dashboards(self, limit: int = 50) -> list[Dashboard]:
        from .dashboard.schemas import Dashboard

        with self._lock:
            rows = self._conn.execute(
                "SELECT payload FROM dashboards ORDER BY created_at DESC LIMIT ?", (limit,)
            ).fetchall()
        return [Dashboard.model_validate_json(r["payload"]) for r in rows]

    def delete_dashboard(self, dashboard_id: str) -> bool:
        with self._lock, self._conn:
            cursor = self._conn.execute(
                "DELETE FROM dashboards WHERE dashboard_id = ?", (dashboard_id,)
            )
        return cursor.rowcount > 0

    # -- retention / deletion & operational telemetry -------------------

    def delete_dataset(self, dataset_id: str) -> list[str]:
        """Remove a dataset and all its versions from SQLite; return Parquet paths to unlink."""
        with self._lock, self._conn:
            rows = self._conn.execute(
                "SELECT payload FROM dataset_versions WHERE dataset_id = ?",
                (dataset_id,),
            ).fetchall()
            paths = [DatasetVersion.model_validate_json(r["payload"]).parquet_path for r in rows]
            self._conn.execute("DELETE FROM dataset_versions WHERE dataset_id = ?", (dataset_id,))
            self._conn.execute("DELETE FROM investigations WHERE dataset=?", (dataset_id,))
            self._conn.execute("DELETE FROM refresh_policies WHERE dataset=?", (dataset_id,))
            self._conn.execute("DELETE FROM refresh_runs WHERE dataset=?", (dataset_id,))
            self._conn.execute("DELETE FROM datasets WHERE dataset_id = ?", (dataset_id,))
        return paths

    def delete_model(self, model_id: str) -> str | None:
        """Delete a registered model entry; return pipeline_path if it existed."""
        from .ml.schemas import ModelVersion

        with self._lock, self._conn:
            row = self._conn.execute(
                "SELECT payload FROM models WHERE model_id = ?", (model_id,)
            ).fetchone()
            if not row:
                return None
            model = ModelVersion.model_validate_json(row["payload"])
            self._conn.execute("DELETE FROM models WHERE model_id = ?", (model_id,))
            return model.pipeline_path

    def system_stats(self, owner: str | None = None) -> dict[str, Any]:
        """Compute live operational counts and job latency percentiles."""
        with self._lock:
            if owner is not None:
                ds_count = int(
                    self._conn.execute(
                        "SELECT COUNT(*) AS c FROM datasets WHERE owner = ?", (owner,)
                    ).fetchone()["c"]
                )
                ver_count = int(
                    self._conn.execute(
                        "SELECT COUNT(*) AS c FROM dataset_versions v "
                        "JOIN datasets d ON d.dataset_id = v.dataset_id WHERE d.owner = ?",
                        (owner,),
                    ).fetchone()["c"]
                )
            else:
                ds_count = int(self._conn.execute("SELECT COUNT(*) AS c FROM datasets").fetchone()["c"])
                ver_count = int(
                    self._conn.execute("SELECT COUNT(*) AS c FROM dataset_versions").fetchone()["c"]
                )
            models_count = int(self._conn.execute("SELECT COUNT(*) AS c FROM models").fetchone()["c"])
            dashboards_count = int(
                self._conn.execute("SELECT COUNT(*) AS c FROM dashboards").fetchone()["c"]
            )
            job_rows = self._conn.execute(
                "SELECT payload FROM jobs ORDER BY created_at DESC LIMIT 500"
            ).fetchall()

        jobs = [Job.model_validate_json(r["payload"]) for r in job_rows]
        if owner is not None:
            jobs = [j for j in jobs if j.owner == owner]

        counts = {"queued": 0, "running": 0, "succeeded": 0, "failed": 0, "cancelled": 0}
        latencies_ms: list[float] = []
        for j in jobs:
            key = j.state.value.lower()
            if key in counts:
                counts[key] += 1
            if j.started_at and j.finished_at and j.state == JobState.SUCCEEDED:
                ms = max(0.0, (j.finished_at - j.started_at).total_seconds() * 1000.0)
                latencies_ms.append(ms)

        latencies_sorted = sorted(latencies_ms)
        p50 = latencies_sorted[len(latencies_sorted) // 2] if latencies_sorted else None
        p95 = (
            latencies_sorted[min(len(latencies_sorted) - 1, int(len(latencies_sorted) * 0.95))]
            if latencies_sorted
            else None
        )
        return {
            "datasets": ds_count,
            "versions": ver_count,
            "models": models_count,
            "dashboards": dashboards_count,
            "jobs": {"total": len(jobs), **counts},
            "latency_ms": {
                "samples": len(latencies_sorted),
                "p50": round(p50, 1) if p50 is not None else None,
                "p95": round(p95, 1) if p95 is not None else None,
            },
        }
