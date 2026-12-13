"""Runtime settings and execution budgets.

The budgets here are the single source of truth for what "bounded" means for
this deployment. They are deliberately conservative: the blueprint forbids
unbounded queries, unbounded output cardinality and unbounded worker use.
"""

from __future__ import annotations

from dataclasses import dataclass
import os
from pathlib import Path

MB = 1024 * 1024


@dataclass(frozen=True)
class Settings:
    # --- storage ---------------------------------------------------------
    root: Path = Path("var")

    # --- ingest limits ---------------------------------------------------
    max_upload_bytes: int = 100 * MB
    max_rows: int = 5_000_000
    max_columns: int = 200

    # --- query & worker budgets ------------------------------------------
    query_memory_limit: str = "1GB"
    query_threads: int = 2
    query_timeout_s: float = 30.0
    max_output_rows: int = 10_000
    max_result_json_bytes: int = 8 * MB
    max_concurrent_jobs: int = 4

    # --- optional schema-only LLM adapter (disabled by default: local-only) -
    llm_endpoint: str = ""
    llm_model: str = ""
    llm_api_key: str = ""
    cors_origins: str = ""

    # --- plan limits -----------------------------------------------------
    default_limit: int = 1_000
    max_limit: int = 10_000
    default_histogram_bins: int = 20
    max_histogram_bins: int = 50
    # Reject plans whose grouped output could explode past this bound.
    max_output_cardinality: int = 1_000_000

    # --- ML Studio budgets ----------------------------------------------
    # Training is bounded the same way queries are: a hard row cap, a bounded
    # feature set, a bounded candidate list and a bounded cross-validation fold
    # count. A request above any of these is refused rather than silently
    # shrunk, so a recorded metric always describes the data that was asked for.
    ml_max_rows: int = 250_000
    ml_max_features: int = 60
    ml_max_candidates: int = 8
    ml_default_cv_folds: int = 3
    ml_max_cv_folds: int = 5
    ml_min_cv_folds: int = 2
    ml_default_test_size: float = 0.2
    # A categorical column with more levels than this is treated as a
    # high-cardinality leakage candidate and kept out of the feature set.
    ml_max_categories: int = 50
    ml_min_class_count: int = 2
    ml_max_importance_features: int = 20
    ml_random_state: int = 42

    # --- insight discovery budgets --------------------------------------
    # A scan enumerates candidate analyses over one dataset version. Every
    # dimension of the enumeration is bounded, and the reported findings are
    # chosen after a multiple-testing correction, so the scan cannot manufacture
    # a "significant" result simply by trying more hypotheses.
    insight_max_rows: int = 250_000
    insight_min_rows: int = 30
    insight_max_measures: int = 12
    insight_max_dimensions: int = 5
    insight_max_groups: int = 25
    insight_max_results: int = 12
    insight_default_alpha: float = 0.05
    insight_default_min_group_size: int = 20
    insight_min_group_size: int = 5

    # --- forecasting budgets --------------------------------------------
    # A forecast aggregates one measure into a bounded time series, then scores
    # candidate models with rolling-origin backtests. The series length, the
    # horizon, the fold count and the candidate list are all bounded, and
    # prediction intervals come from backtest residuals rather than an assumed
    # distribution.
    forecast_max_rows: int = 250_000
    forecast_min_rows: int = 30
    forecast_max_points: int = 2_000
    forecast_min_points: int = 8
    forecast_default_horizon: int = 5
    forecast_max_horizon: int = 60
    forecast_default_folds: int = 3
    forecast_max_folds: int = 5
    forecast_min_folds: int = 2
    forecast_min_train_points: int = 4
    forecast_default_interval: float = 0.8
    forecast_max_candidates: int = 5

    # --- anomaly detection budgets --------------------------------------
    # A scan flags rows whose value sits far from the robust centre of a
    # numeric column. The loaded rows, the grouping cardinality and the number
    # of reported anomalies are all bounded; thresholds are stated in the run.
    anomaly_max_rows: int = 250_000
    anomaly_min_rows: int = 30
    anomaly_max_results: int = 200
    anomaly_max_groups: int = 25
    anomaly_min_threshold: float = 0.5
    anomaly_max_threshold: float = 10.0

    # --- clustering budgets ---------------------------------------------
    # k-means over a bounded numeric feature set, with a bounded search over the
    # number of clusters. When k is not fixed it is chosen by silhouette score.
    cluster_max_rows: int = 100_000
    cluster_min_rows: int = 30
    cluster_max_features: int = 20
    cluster_min_clusters: int = 2
    cluster_max_clusters: int = 8
    cluster_default_clusters: int = 3
    cluster_max_iters: int = 300

    # --- what-if (scenario) budgets -------------------------------------
    # A scenario re-aggregates a bounded measure after applying one explicit,
    # uniform adjustment to every row in scope. The adjustment magnitude and
    # the grouped cardinality are bounded so a scenario cannot be an excuse for
    # an unbounded recomputation.
    scenario_max_rows: int = 250_000
    scenario_max_groups: int = 50
    scenario_max_relative_delta: float = 10.0

    # --- multi-table (join) budgets -------------------------------------
    # A join reads two immutable versions, checks key cardinality, and returns
    # either a bounded preview or a bounded group-by over the joined relation.
    join_max_rows: int = 250_000
    join_preview_rows: int = 100
    join_max_groups: int = 50

    # --- data explorer --------------------------------------------------
    # Raw-row preview is read-only and bounded; it must never become an export.
    preview_max_rows: int = 200

    # --- dashboards -----------------------------------------------------
    dashboard_max_items: int = 24

    @property
    def datasets_dir(self) -> Path:
        return self.root / "datasets"

    @property
    def models_dir(self) -> Path:
        return self.root / "models"

    @property
    def results_dir(self) -> Path:
        return self.root / "results"

    @property
    def uploads_dir(self) -> Path:
        return self.root / "uploads"

    @property
    def db_path(self) -> Path:
        return self.root / "prism.db"

    def ensure_dirs(self) -> None:
        for d in (self.root, self.datasets_dir, self.results_dir, self.uploads_dir, self.models_dir):
            d.mkdir(parents=True, exist_ok=True)

    @classmethod
    def from_env(cls) -> Settings:
        def _int(name: str, default: int) -> int:
            raw = os.getenv(name)
            return int(raw) if raw and raw.strip().isdigit() else default

        upload_mb = _int("PRISM_MAX_UPLOAD_MB", 100)
        return cls(
            root=Path(os.getenv("PRISM_STORAGE_DIR", "var")),
            max_upload_bytes=max(1, upload_mb) * MB,
            query_memory_limit=os.getenv("PRISM_QUERY_MEMORY_LIMIT", "1GB"),
            query_threads=max(1, _int("PRISM_QUERY_THREADS", 2)),
            max_concurrent_jobs=max(1, _int("PRISM_MAX_CONCURRENT_JOBS", 4)),
            llm_endpoint=os.getenv("PRISM_LLM_ENDPOINT", "").strip(),
            llm_model=os.getenv("PRISM_LLM_MODEL", "").strip(),
            llm_api_key=os.getenv("PRISM_LLM_API_KEY", "").strip(),
            cors_origins=os.getenv("PRISM_CORS_ORIGINS", "").strip(),
        )


DEFAULT_SETTINGS = Settings.from_env()
