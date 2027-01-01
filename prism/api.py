"""HTTP API.

The API exposes three things and nothing more: datasets (immutable versions),
plans (proposed or explicitly supplied), and jobs (the truthful record of what
was executed). A question that cannot be turned into a valid plan returns a
clarification or an abstention instead of a fabricated answer.
"""

from __future__ import annotations

import asyncio
from contextlib import asynccontextmanager
import json
from pathlib import Path
from typing import Any

from fastapi import BackgroundTasks, Depends, FastAPI, File, Form, Header, HTTPException, Query, Request, UploadFile
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse, JSONResponse, PlainTextResponse, Response, StreamingResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field

from . import investigations, refresh
from .anomaly.schemas import AnomalyPlan
from .anomaly.service import AnomalyService
from .cluster.schemas import ClusterPlan
from .cluster.service import ClusterService
from .config import DEFAULT_SETTINGS, Settings
from .dashboard.service import DashboardService
from .errors import NotFoundError, PlanValidationError, PrismError
from .forecast.schemas import ForecastPlan
from .forecast.service import ForecastService
from .insights.schemas import InsightScanPlan
from .insights.service import InsightService
from .metrics import MetricDraft, define_metric, binding_issues, evaluate_metric_on_version
from .ml.schemas import TrainPlan
from .ml.service import MLStudioService
from .multitable.schemas import JoinPlan
from .multitable.service import MultiTableService
from .scenario.schemas import ScenarioAdjustment, ScenarioPlan
from .scenario.service import ScenarioService
from .schemas import AnalysisPlan, ChartSpec, CsvSeparator, Filter, PlannerOutcome, TimeGrain
from .service import AnalystService


class QuestionRequest(BaseModel):
    dataset_version: str
    question: str


class ValidationRequest(BaseModel):
    dataset_version: str
    plan: AnalysisPlan


class ReplayRequest(BaseModel):
    dataset_version: str


class AnalysisRequest(BaseModel):
    plan: AnalysisPlan | None = None
    dataset_version: str | None = None
    dataset: str | None = None
    question: str | None = None
    owner: str = "local"


class TrainPreviewRequest(BaseModel):
    dataset_version: str
    target: str
    task: str | None = None
    feature_columns: list[str] | None = None
    exclude_columns: list[str] | None = None
    split_strategy: str | None = None
    group_column: str | None = None
    time_column: str | None = None
    primary_metric: str | None = None
    candidates: list[str] | None = None
    cv_folds: int | None = None
    test_size: float | None = None
    subgroup_column: str | None = None
    description: str | None = None


class TrainValidationRequest(BaseModel):
    dataset_version: str
    plan: TrainPlan


class TrainingRequest(BaseModel):
    dataset_version: str
    plan: TrainPlan | None = None
    target: str | None = None
    task: str | None = None
    primary_metric: str | None = None
    candidates: list[str] | None = None
    split_strategy: str | None = None
    group_column: str | None = None
    time_column: str | None = None
    cv_folds: int | None = None
    test_size: float | None = None
    subgroup_column: str | None = None
    feature_columns: list[str] | None = None
    exclude_columns: list[str] | None = None
    owner: str = "local"


class PredictRequest(BaseModel):
    rows: list[dict[str, Any]]


class ModelEvaluateRequest(BaseModel):
    dataset_version: str
    limit: int | None = None


class MetricEvaluateRequest(BaseModel):
    dataset_version: str
    revision: int | None = None
    group_by: str | None = None
    time_grain: TimeGrain | None = None
    filters: list[Filter] = Field(default_factory=list)


class ScanPreviewRequest(BaseModel):
    dataset_version: str
    kinds: list[str] | None = None
    temporal_column: str | None = None
    measure_columns: list[str] | None = None
    dimension_columns: list[str] | None = None
    min_group_size: int | None = None
    alpha: float | None = None
    max_insights: int | None = None
    max_dimensions: int | None = None
    max_groups: int | None = None
    description: str | None = None


class ScanValidationRequest(BaseModel):
    dataset_version: str
    plan: InsightScanPlan


class ScanRequest(BaseModel):
    dataset_version: str
    plan: InsightScanPlan | None = None
    kinds: list[str] | None = None
    temporal_column: str | None = None
    measure_columns: list[str] | None = None
    dimension_columns: list[str] | None = None
    min_group_size: int | None = None
    alpha: float | None = None
    max_insights: int | None = None
    max_dimensions: int | None = None
    max_groups: int | None = None
    description: str | None = None
    owner: str = "local"


class ForecastPreviewRequest(BaseModel):
    dataset_version: str
    temporal_column: str | None = None
    measure_column: str | None = None
    aggregation: str | None = None
    time_grain: str | None = None
    horizon: int | None = None
    season_length: int | None = None
    backtest_folds: int | None = None
    interval_level: float | None = None
    candidates: list[str] | None = None
    description: str | None = None


class ForecastValidationRequest(BaseModel):
    dataset_version: str
    plan: ForecastPlan


class ForecastRequest(BaseModel):
    dataset_version: str
    plan: ForecastPlan | None = None
    temporal_column: str | None = None
    measure_column: str | None = None
    aggregation: str | None = None
    time_grain: str | None = None
    horizon: int | None = None
    season_length: int | None = None
    backtest_folds: int | None = None
    interval_level: float | None = None
    candidates: list[str] | None = None
    description: str | None = None
    owner: str = "local"


class AnomalyPreviewRequest(BaseModel):
    dataset_version: str
    column: str | None = None
    method: str | None = None
    threshold: float | None = None
    group_by: list[str] | None = None
    limit: int | None = None
    description: str | None = None


class AnomalyValidationRequest(BaseModel):
    dataset_version: str
    plan: AnomalyPlan


class AnomalyRequest(BaseModel):
    dataset_version: str
    plan: AnomalyPlan | None = None
    column: str | None = None
    method: str | None = None
    threshold: float | None = None
    group_by: list[str] | None = None
    limit: int | None = None
    description: str | None = None
    owner: str = "local"


class ClusterPreviewRequest(BaseModel):
    dataset_version: str
    features: list[str] | None = None
    n_clusters: int | None = None
    description: str | None = None


class ClusterValidationRequest(BaseModel):
    dataset_version: str
    plan: ClusterPlan


class ClusterRequest(BaseModel):
    dataset_version: str
    plan: ClusterPlan | None = None
    features: list[str] | None = None
    n_clusters: int | None = None
    description: str | None = None
    owner: str = "local"


class ScenarioPreviewRequest(BaseModel):
    dataset_version: str
    measure_column: str | None = None
    aggregation: str | None = None
    group_by: list[str] | None = None
    adjustment: ScenarioAdjustment | None = None
    limit: int | None = None
    description: str | None = None


class ScenarioValidationRequest(BaseModel):
    dataset_version: str
    plan: ScenarioPlan


class ScenarioRequest(BaseModel):
    dataset_version: str
    plan: ScenarioPlan | None = None
    measure_column: str | None = None
    aggregation: str | None = None
    group_by: list[str] | None = None
    adjustment: ScenarioAdjustment | None = None
    limit: int | None = None
    description: str | None = None
    owner: str = "local"


class JoinPreviewRequest(BaseModel):
    left_version: str
    right_version: str
    left_key: str | None = None
    right_key: str | None = None
    how: str | None = None
    group_by: list[str] | None = None
    measure: str | None = None
    aggregation: str | None = None
    preview_limit: int | None = None
    description: str | None = None


class JoinValidationRequest(BaseModel):
    left_version: str
    right_version: str
    plan: JoinPlan


class JoinRequest(BaseModel):
    left_version: str
    right_version: str
    plan: JoinPlan | None = None
    left_key: str | None = None
    right_key: str | None = None
    how: str | None = None
    group_by: list[str] | None = None
    measure: str | None = None
    aggregation: str | None = None
    preview_limit: int | None = None
    description: str | None = None
    owner: str = "local"


class DashboardCreateRequest(BaseModel):
    name: str
    description: str | None = None
    owner: str = "local"


class DashboardUpdateRequest(BaseModel):
    name: str | None = None
    description: str | None = None


class DashboardItemRequest(BaseModel):
    analysis_id: str
    title: str | None = None
    note: str | None = None
    chart: ChartSpec | None = None


class DashboardItemEditRequest(BaseModel):
    chart: ChartSpec | None = None
    title: str | None = None
    note: str | None = None


class PatchColumnRequest(BaseModel):
    dtype: str | None = None
    role: str | None = None


def get_service() -> AnalystService:
    """Overridable dependency so tests can inject a service."""
    global _SERVICE
    if _SERVICE is None:
        settings: Settings = _SETTINGS or DEFAULT_SETTINGS
        _SERVICE = AnalystService(settings)
    return _SERVICE


def get_ml_service() -> MLStudioService:
    """Overridable dependency for the ML Studio service."""
    global _ML_SERVICE
    if _ML_SERVICE is None:
        settings: Settings = _SETTINGS or DEFAULT_SETTINGS
        _ML_SERVICE = MLStudioService(settings)
    return _ML_SERVICE


def get_insight_service() -> InsightService:
    """Overridable dependency for the insight discovery service."""
    global _INSIGHT_SERVICE
    if _INSIGHT_SERVICE is None:
        settings: Settings = _SETTINGS or DEFAULT_SETTINGS
        _INSIGHT_SERVICE = InsightService(settings)
    return _INSIGHT_SERVICE


def get_forecast_service() -> ForecastService:
    """Overridable dependency for the forecasting service."""
    global _FORECAST_SERVICE
    if _FORECAST_SERVICE is None:
        settings: Settings = _SETTINGS or DEFAULT_SETTINGS
        _FORECAST_SERVICE = ForecastService(settings)
    return _FORECAST_SERVICE


def get_anomaly_service() -> AnomalyService:
    """Overridable dependency for the anomaly detection service."""
    global _ANOMALY_SERVICE
    if _ANOMALY_SERVICE is None:
        settings: Settings = _SETTINGS or DEFAULT_SETTINGS
        _ANOMALY_SERVICE = AnomalyService(settings)
    return _ANOMALY_SERVICE


def get_cluster_service() -> ClusterService:
    """Overridable dependency for the clustering service."""
    global _CLUSTER_SERVICE
    if _CLUSTER_SERVICE is None:
        settings: Settings = _SETTINGS or DEFAULT_SETTINGS
        _CLUSTER_SERVICE = ClusterService(settings)
    return _CLUSTER_SERVICE


def get_scenario_service() -> ScenarioService:
    """Overridable dependency for the scenario calculator service."""
    global _SCENARIO_SERVICE
    if _SCENARIO_SERVICE is None:
        settings: Settings = _SETTINGS or DEFAULT_SETTINGS
        _SCENARIO_SERVICE = ScenarioService(settings)
    return _SCENARIO_SERVICE


def get_join_service() -> MultiTableService:
    """Overridable dependency for the multi-table (join) service."""
    global _JOIN_SERVICE
    if _JOIN_SERVICE is None:
        settings: Settings = _SETTINGS or DEFAULT_SETTINGS
        _JOIN_SERVICE = MultiTableService(settings)
    return _JOIN_SERVICE


def get_dashboard_service() -> DashboardService:
    """Overridable dependency for the dashboard service."""
    global _DASHBOARD_SERVICE
    if _DASHBOARD_SERVICE is None:
        settings: Settings = _SETTINGS or DEFAULT_SETTINGS
        _DASHBOARD_SERVICE = DashboardService(settings)
    return _DASHBOARD_SERVICE


_SETTINGS: Settings | None = None
_SERVICE: AnalystService | None = None
_ML_SERVICE: MLStudioService | None = None
_INSIGHT_SERVICE: InsightService | None = None
_FORECAST_SERVICE: ForecastService | None = None
_ANOMALY_SERVICE: AnomalyService | None = None
_CLUSTER_SERVICE: ClusterService | None = None
_SCENARIO_SERVICE: ScenarioService | None = None
_JOIN_SERVICE: MultiTableService | None = None
_DASHBOARD_SERVICE: DashboardService | None = None


class _APIPrefixMiddleware:
    """Accept the Vite dev-proxy `/api` prefix in single-origin deployments.

    The frontend defaults to `VITE_API_BASE=/api`. In dev, Vite proxies and
    strips that prefix. When the API serves `web/dist` directly, no proxy exists,
    so we strip `/api` here to keep the default build working.
    """

    def __init__(self, app: FastAPI) -> None:
        self.app = app

    async def __call__(self, scope, receive, send):  # type: ignore[override]
        if scope.get("type") in {"http", "websocket"}:
            path = scope.get("path", "")
            if path == "/api" or path.startswith("/api/"):
                scope = dict(scope)
                scope["path"] = path[4:] or "/"
                raw = scope.get("raw_path")
                if isinstance(raw, (bytes, bytearray)):
                    scope["raw_path"] = raw[4:] or b"/"
        await self.app(scope, receive, send)


def build_app(
    settings: Settings | None = None,
    service: AnalystService | None = None,
    ml_service: MLStudioService | None = None,
    insight_service: InsightService | None = None,
    forecast_service: ForecastService | None = None,
    anomaly_service: AnomalyService | None = None,
    cluster_service: ClusterService | None = None,
    scenario_service: ScenarioService | None = None,
    join_service: MultiTableService | None = None,
    dashboard_service: DashboardService | None = None,
) -> FastAPI:
    global _SERVICE, _SETTINGS, _ML_SERVICE, _INSIGHT_SERVICE, _FORECAST_SERVICE
    global _ANOMALY_SERVICE, _CLUSTER_SERVICE, _SCENARIO_SERVICE, _JOIN_SERVICE
    global _DASHBOARD_SERVICE
    _SETTINGS = settings
    _SERVICE = service
    _ML_SERVICE = ml_service
    _INSIGHT_SERVICE = insight_service
    _FORECAST_SERVICE = forecast_service
    _ANOMALY_SERVICE = anomaly_service
    _CLUSTER_SERVICE = cluster_service
    _SCENARIO_SERVICE = scenario_service
    _JOIN_SERVICE = join_service
    _DASHBOARD_SERVICE = dashboard_service

    @asynccontextmanager
    async def lifespan(app: FastAPI):
        try:
            get_service().store.recover_stale_jobs()
        except Exception:
            pass
        with refresh.scheduler(get_service()):
            yield

    app = FastAPI(
        title="PRISM",
        version="0.1.0",
        description=(
            "Evidence-first data analytics and AutoML platform. Every returned number "
            "comes from a bounded execution over an immutable dataset version."
        ),
        lifespan=lifespan,
    )

    # The bundled web UI runs on a different dev-server origin, so allow local Vite ports.
    extra_origins = [
        o.strip()
        for o in ((settings.cors_origins if settings else DEFAULT_SETTINGS.cors_origins) or "").split(",")
        if o.strip()
    ]
    app.add_middleware(
        CORSMiddleware,
        allow_origins=[
            "http://localhost:5173",
            "http://127.0.0.1:5173",
            *extra_origins,
        ],
        allow_origin_regex=r"https?://(localhost|127\.0\.0\.1)(:\d+)?$",
        allow_methods=["*"],
        allow_headers=["*"],
    )

    def _owner_header(x_prism_owner: str | None = Header(default=None)) -> str | None:
        return x_prism_owner.strip() if x_prism_owner and x_prism_owner.strip() else None

    @app.get("/analyses/{replay_id}/investigations")
    def investigation_options(replay_id: str, owner: str | None = Depends(_owner_header), service=Depends(get_service)):
        _, _, _, dimensions, reason = investigations.context(service, replay_id, owner or "local")
        return dict(dimensions=dimensions, reason=reason, saved=service.store.investigations(replay_id))

    @app.post("/analyses/{replay_id}/investigations")
    def investigate(replay_id: str, draft: investigations.Breakdown, owner: str | None = Depends(_owner_header), service=Depends(get_service)):
        return investigations.investigate(service, replay_id, owner or "local", draft)

    @app.get("/analyses/{replay_id}/investigations/{report_id}")
    def saved_investigation(replay_id: str, report_id: int, owner: str | None = Depends(_owner_header), service=Depends(get_service)):
        service.get_analysis_bundle(replay_id, owner=owner or "local")
        report = service.store.investigation(replay_id, report_id)
        if report is None:
            raise NotFoundError("Investigation not found.")
        return report

    @app.get("/datasets/{dataset_id}/refresh")
    def refresh_status(dataset_id: str, owner: str | None = Depends(_owner_header), service=Depends(get_service)):
        return refresh.status(service, dataset_id, owner or "local")

    @app.put("/datasets/{dataset_id}/refresh")
    def configure_refresh(dataset_id: str, policy: refresh.RefreshPolicy, owner: str | None = Depends(_owner_header), service=Depends(get_service)):
        refresh.configure(service, dataset_id, owner or "local", policy)
        return refresh.status(service, dataset_id, owner or "local")

    @app.post("/datasets/{dataset_id}/refresh")
    def refresh_now(dataset_id: str, owner: str | None = Depends(_owner_header), service=Depends(get_service)):
        return refresh.run_refresh(service, dataset_id, owner or "local")

    @app.exception_handler(PrismError)
    async def prism_error_handler(_request, exc: PrismError) -> JSONResponse:
        payload: dict[str, Any] = {"detail": str(exc), "type": type(exc).__name__}
        issues = getattr(exc, "issues", None)
        if issues:
            payload["issues"] = [
                issue.model_dump() if hasattr(issue, "model_dump") else issue for issue in issues
            ]
        return JSONResponse(status_code=exc.status_code, content=payload)

    # -- health ---------------------------------------------------------

    @app.get("/health", tags=["meta"])
    def health(service: AnalystService = Depends(get_service)) -> dict[str, Any]:
        return {
            "status": "ok",
            "datasets": len(service.store.list_datasets()),
            "settings": {
                "max_upload_bytes": service.settings.max_upload_bytes,
                "max_output_rows": service.settings.max_output_rows,
                "query_timeout_s": service.settings.query_timeout_s,
                "query_memory_limit": service.settings.query_memory_limit,
                "max_concurrent_jobs": service.settings.max_concurrent_jobs,
            },
        }

    @app.get("/system/status", tags=["meta"])
    def system_status(
        owner_header: str | None = Depends(_owner_header),
        service: AnalystService = Depends(get_service),
    ) -> dict[str, Any]:
        stats = service.store.system_stats(owner=owner_header)
        storage_bytes = 0
        if service.settings.root.exists():
            storage_bytes = sum(
                f.stat().st_size for f in service.settings.root.rglob("*") if f.is_file()
            )
        ds_list = service.store.list_datasets(owner=owner_header)
        pii_cols = 0
        for ds in ds_list:
            latest = service.store.latest_version(ds["dataset_id"])
            if latest:
                pii_cols += sum(1 for c in latest.columns if c.pii_type)
        llm_active = bool(service.settings.llm_endpoint and service.settings.llm_api_key)
        return {
            **stats,
            "storage_bytes": storage_bytes,
            "pii_redacted_columns": pii_cols,
            "privacy_mode": "hybrid_redacted_schema_llm" if llm_active else "local_cpu_deterministic",
            "budgets": {
                "max_upload_mb": round(service.settings.max_upload_bytes / (1024 * 1024)),
                "max_rows": service.settings.max_rows,
                "query_timeout_s": service.settings.query_timeout_s,
                "query_memory_limit": service.settings.query_memory_limit,
                "max_concurrent_jobs": service.settings.max_concurrent_jobs,
                "ml_max_rows": service.settings.ml_max_rows,
            },
        }

    # -- datasets -------------------------------------------------------

    @app.post("/datasets", tags=["datasets"])
    async def upload_dataset(
        request: Request,
        file: UploadFile = File(...),
        dataset_id: str | None = Form(default=None),
        name: str | None = Form(default=None),
        separator: CsvSeparator = Form(default=","),
        owner_header: str | None = Depends(_owner_header),
        service: AnalystService = Depends(get_service),
    ):
        # FastAPI treats an empty form string as omitted; reject it explicitly.
        if (await request.form()).get("separator") == "":
            raise HTTPException(status_code=422, detail="CSV separator must not be empty.")
        cap = service.settings.max_upload_bytes
        if file.size is not None and file.size > cap:
            raise HTTPException(status_code=413, detail="Upload exceeds the configured byte limit.")
        data = await file.read(cap + 1)
        if not data:
            raise HTTPException(status_code=422, detail="Uploaded file is empty.")
        return service.create_dataset(
            filename=file.filename or "upload.csv",
            data=data,
            dataset_id=dataset_id,
            name=name,
            owner=owner_header or "local",
            separator=separator,
        )

    @app.get("/datasets/demos", tags=["datasets"])
    def list_demo_datasets():
        return {"demos": _available_demos()}

    @app.post("/datasets/demo/{slug}", tags=["datasets"])
    def load_demo_dataset(
        slug: str,
        owner_header: str | None = Depends(_owner_header),
        service: AnalystService = Depends(get_service),
    ):
        demo = _find_demo(slug)
        if demo is None:
            raise HTTPException(status_code=404, detail=f"Demo dataset '{slug}' was not found.")
        path = Path(__file__).resolve().parents[1] / "data" / demo["filename"]
        if not path.is_file():
            raise HTTPException(status_code=404, detail=f"Demo file '{demo['filename']}' is missing.")
        return service.create_dataset(
            filename=demo["filename"],
            data=path.read_bytes(),
            name=demo["title"],
            owner=owner_header or "local",
        )

    @app.get("/datasets", tags=["datasets"])
    def list_datasets(
        owner_header: str | None = Depends(_owner_header),
        service: AnalystService = Depends(get_service),
    ):
        return {"datasets": service.store.list_datasets(owner=owner_header)}

    @app.get("/datasets/{dataset_id}/versions", tags=["datasets"])
    def list_versions(
        dataset_id: str,
        owner_header: str | None = Depends(_owner_header),
        service: AnalystService = Depends(get_service),
    ):
        if owner_header is not None:
            ds_owner = service.store.get_dataset_owner(dataset_id)
            if ds_owner is not None and ds_owner != owner_header:
                raise HTTPException(status_code=403, detail="Cross-workspace dataset access denied.")
        return {"versions": service.store.list_versions(dataset_id)}

    @app.delete("/datasets/{dataset_id}", tags=["datasets"])
    def delete_dataset(
        dataset_id: str,
        owner_header: str | None = Depends(_owner_header),
        service: AnalystService = Depends(get_service),
    ):
        """Delete a dataset and purge its versioned Parquet files for retention governance."""
        return service.delete_dataset(dataset_id, owner=owner_header)

    @app.get("/versions/{version_id}", tags=["datasets"])
    def get_version(
        version_id: str,
        owner_header: str | None = Depends(_owner_header),
        service: AnalystService = Depends(get_service),
    ):
        return service.get_version(version_id, owner=owner_header)

    @app.get("/versions/{version_id}/columns/{column_id}/profile", tags=["datasets"])
    def column_profile(
        version_id: str,
        column_id: str,
        owner_header: str | None = Depends(_owner_header),
        service: AnalystService = Depends(get_service),
    ):
        """Return bounded live distribution statistics & bins for one column."""
        return service.column_profile(version_id, column_id, owner=owner_header)

    @app.get("/versions/{version_id}/export", tags=["datasets"])
    def export_version(
        version_id: str,
        format: str = "csv",
        owner_header: str | None = Depends(_owner_header),
        service: AnalystService = Depends(get_service),
    ):
        fmt = "parquet" if format == "parquet" else "csv"
        data, media_type, filename = service.export_version(version_id, fmt=fmt, owner=owner_header)
        return Response(
            content=data,
            media_type=media_type,
            headers={"content-disposition": f'attachment; filename="{filename}"'},
        )

    @app.get("/versions/{version_id}/rows", tags=["datasets"])
    def preview_rows(
        version_id: str,
        offset: int = 0,
        limit: int = 50,
        owner_header: str | None = Depends(_owner_header),
        service: AnalystService = Depends(get_service),
    ):
        """Bounded, read-only row preview for a dataset version."""
        return service.preview_rows(version_id, offset=offset, limit=limit, owner=owner_header)

    @app.patch("/versions/{version_id}/columns/{column_id}", tags=["datasets"])
    def patch_column(
        version_id: str,
        column_id: str,
        request: PatchColumnRequest,
        owner_header: str | None = Depends(_owner_header),
        service: AnalystService = Depends(get_service),
    ):
        """Explicitly correct a column's semantic type or role (emits a new immutable version)."""
        return service.patch_column(
            version_id,
            column_id,
            dtype=request.dtype,
            role=request.role,
            owner=owner_header,
        )

    # -- planning -------------------------------------------------------

    @app.get("/plans/context/{version_id}", tags=["plans"])
    def plan_context(
        version_id: str,
        owner_header: str | None = Depends(_owner_header),
        service: AnalystService = Depends(get_service),
    ):
        """Inspect the exact schema-only, PII-redacted metadata payload shared with any planner."""
        from .llm import build_redacted_schema_context

        dv = service.get_version(version_id, owner=owner_header)
        return build_redacted_schema_context(dv)

    @app.post("/plans/preview", tags=["plans"])
    def preview_plan(
        request: QuestionRequest,
        owner_header: str | None = Depends(_owner_header),
        service: AnalystService = Depends(get_service),
    ):
        """Translate a question into a plan without executing anything."""
        return service.plan_question(request.dataset_version, request.question, owner=owner_header)

    @app.post("/plans/validate", tags=["plans"])
    def validate_plan_endpoint(
        request: ValidationRequest,
        owner_header: str | None = Depends(_owner_header),
        service: AnalystService = Depends(get_service),
    ):
        dv, issues = service.validate(request.dataset_version, request.plan, owner=owner_header)
        return {
            "dataset_version": dv.id,
            "valid": not any(issue.is_error for issue in issues),
            "issues": [issue.model_dump() for issue in issues],
        }

    @app.get("/metrics", tags=["metrics"])
    def list_metrics(dataset_version: str | None = None, owner: str | None = Depends(_owner_header),
                     service: AnalystService = Depends(get_service)):
        workspace = owner or "local"
        version = service.get_version(dataset_version, workspace) if dataset_version else None
        return {"metrics": [{**m.model_dump(), "formula": m.formula(),
                             "issues": binding_issues(m, version) if version else []}
                            for m in service.store.latest_metrics(workspace)]}

    @app.post("/metrics", tags=["metrics"], status_code=201)
    def create_metric(draft: MetricDraft, owner: str | None = Depends(_owner_header),
                      service: AnalystService = Depends(get_service)):
        workspace = owner or "local"
        metric = define_metric(draft, service.get_version(draft.dataset_version, workspace), 1)
        service.store.save_metric(workspace, metric)
        return metric

    @app.put("/metrics/{metric_id}", tags=["metrics"])
    def revise_metric(metric_id: str, draft: MetricDraft, expected_revision: int = Query(ge=1),
                      owner: str | None = Depends(_owner_header), service: AnalystService = Depends(get_service)):
        workspace = owner or "local"
        old = service.store.get_metric(workspace, metric_id, expected_revision)
        if old is None:
            raise NotFoundError("Metric revision was not found in this workspace.")
        if old.name != draft.name:
            raise PlanValidationError("Keep the existing name when revising a metric.")
        metric = define_metric(draft, service.get_version(draft.dataset_version, workspace), expected_revision + 1)
        service.store.save_metric(workspace, metric)
        return metric

    @app.get("/metrics/{metric_id}/revisions", tags=["metrics"])
    def list_metric_revisions(metric_id: str, owner: str | None = Depends(_owner_header),
                              service: AnalystService = Depends(get_service)):
        workspace = owner or "local"
        revisions = service.store.list_metric_revisions(workspace, metric_id)
        if not revisions:
            raise NotFoundError(f"Metric '{metric_id}' was not found in this workspace.")
        return {"revisions": [{**m.model_dump(), "formula": m.formula()} for m in revisions]}

    @app.post("/metrics/{metric_id}/evaluate", tags=["metrics"])
    def evaluate_metric(metric_id: str, request: MetricEvaluateRequest,
                        owner: str | None = Depends(_owner_header),
                        service: AnalystService = Depends(get_service)):
        workspace = owner or "local"
        dv = service.get_version(request.dataset_version, workspace)
        revisions = service.store.list_metric_revisions(workspace, metric_id)
        if not revisions:
            raise NotFoundError(f"Metric '{metric_id}' was not found in this workspace.")
        metric = (
            next((m for m in revisions if m.revision == request.revision), None)
            if request.revision is not None
            else revisions[0]
        )
        if metric is None:
            raise NotFoundError(f"Metric '{metric_id}' revision {request.revision} was not found.")
        return evaluate_metric_on_version(
            metric,
            dv,
            service.settings,
            group_by=request.group_by,
            time_grain=request.time_grain,
            filters=request.filters,
        )

    # -- analyses -------------------------------------------------------

    @app.get("/analyses", tags=["analyses"])
    def saved_analyses(offset: int = Query(0, ge=0), limit: int = Query(50, ge=1, le=100),
                       owner: str | None = Depends(_owner_header), service: AnalystService = Depends(get_service)):
        saved = service.store.saved_analyses(owner or "local", offset, limit + 1)
        return {"analyses": saved[:limit], "has_more": len(saved) > limit}

    @app.get("/analyses/{analysis_id}/replay-preview", tags=["analyses"])
    def replay_preview(analysis_id: str, dataset_version: str, owner: str | None = Depends(_owner_header),
                       service: AnalystService = Depends(get_service)):
        _, _, issues, changes = service.replay_preview(analysis_id, dataset_version, owner or "local")
        return {"valid": not any(issue.is_error for issue in issues), "issues": issues, "schema_changes": changes}

    @app.post("/analyses/{analysis_id}/replay", tags=["analyses"])
    def replay_analysis(analysis_id: str, request: ReplayRequest, background: BackgroundTasks,
                        owner: str | None = Depends(_owner_header), service: AnalystService = Depends(get_service)):
        workspace = owner or "local"
        run, plan, issues, _ = service.replay_preview(analysis_id, request.dataset_version, workspace)
        if any(issue.is_error for issue in issues):
            raise PlanValidationError("The new snapshot is incompatible with this saved analysis.", issues)
        submission = service.submit(plan.dataset_version, plan=plan, question=run.source_question,
                                    owner=workspace, replay_of=analysis_id)
        background.add_task(service.run_job, submission.job.id)
        return {"analysis_id": submission.analysis_id, "job_id": submission.job.id}

    @app.get("/analyses/{analysis_id}/comparison", tags=["analyses"])
    def replay_comparison(analysis_id: str, offset: int = Query(0, ge=0), limit: int = Query(25, ge=1, le=100),
                          include_unchanged: bool = False, owner: str | None = Depends(_owner_header),
                          service: AnalystService = Depends(get_service)):
        return service.comparison(analysis_id, owner or "local", offset, limit, include_unchanged)

    @app.post("/analyses", tags=["analyses"])
    def submit_analysis(
        request: AnalysisRequest,
        background: BackgroundTasks,
        owner_header: str | None = Depends(_owner_header),
        service: AnalystService = Depends(get_service),
    ):
        version_id = request.dataset_version
        if version_id is None:
            if not request.dataset:
                raise HTTPException(
                    status_code=422,
                    detail="Provide 'dataset_version' or 'dataset'.",
                )
            latest = service.store.latest_version(request.dataset)
            if latest is None:
                raise HTTPException(
                    status_code=404, detail=f"Dataset '{request.dataset}' was not found."
                )
            version_id = latest.id

        effective_owner = owner_header or request.owner
        submission = service.submit(
            version_id,
            question=request.question,
            plan=request.plan,
            owner=effective_owner,
        )

        if submission.job is None:
            planner = submission.planner
            return {
                "outcome": planner.outcome.value if planner else "abstain",
                "question": planner.question if planner else None,
                "reason": planner.reason if planner else None,
                "clarify_options": planner.clarify_options if planner else [],
            }

        background.add_task(service.run_job, submission.job.id)
        return {
            "outcome": "job",
            "job_id": submission.job.id,
            "analysis_id": submission.analysis_id,
            "state": submission.job.state.value,
        }

    @app.get("/analyses/{analysis_id}", tags=["analyses"])
    def get_analysis(
        analysis_id: str,
        owner_header: str | None = Depends(_owner_header),
        service: AnalystService = Depends(get_service),
    ):
        bundle = service.get_analysis_bundle(analysis_id, owner=owner_header)
        result = bundle["result"]
        return {
            "analysis": bundle["analysis"],
            "result": result,
            "evidence": _evidence_summary(result),
        }

    @app.get("/analyses/{analysis_id}/report", tags=["analyses"])
    def download_analysis_report(
        analysis_id: str,
        format: str = "md",
        owner_header: str | None = Depends(_owner_header),
        service: AnalystService = Depends(get_service),
    ):
        bundle = service.get_analysis_bundle(analysis_id, owner=owner_header)
        analysis = bundle["analysis"]
        result = bundle["result"]
        if format == "json":
            payload = {
                "analysis": analysis.model_dump(mode="json"),
                "result": result.model_dump(mode="json") if result else None,
                "evidence": _evidence_summary(result),
            }
            return JSONResponse(
                content=payload,
                headers={"content-disposition": f'attachment; filename="{analysis_id}.evidence.json"'},
            )
        md = _analysis_markdown_report(analysis, result)
        return PlainTextResponse(
            content=md,
            media_type="text/markdown; charset=utf-8",
            headers={"content-disposition": f'attachment; filename="{analysis_id}.evidence.md"'},
        )

    # -- jobs -----------------------------------------------------------

    @app.get("/jobs/{job_id}", tags=["jobs"])
    def get_job(
        job_id: str,
        owner_header: str | None = Depends(_owner_header),
        service: AnalystService = Depends(get_service),
    ):
        job = service.get_job(job_id, owner=owner_header)
        payload: dict[str, Any] = {"job": job, "result": None, "analysis": None}
        if job.analysis_id:
            bundle = service.get_analysis_bundle(job.analysis_id, owner=owner_header)
            payload["analysis"] = bundle["analysis"]
            payload["result"] = bundle["result"]
        return payload

    @app.get("/jobs/{job_id}/events", tags=["jobs"])
    async def stream_job_events(
        job_id: str,
        owner_header: str | None = Depends(_owner_header),
        service: AnalystService = Depends(get_service),
    ):
        """Server-Sent Events stream reporting job state and execution progress."""
        # Validate access before starting the stream.
        service.get_job(job_id, owner=owner_header)

        async def _events():
            last_key: tuple[str, str | None, int] | None = None
            for _ in range(1200):  # bounded ~3 min stream
                current = service.get_job(job_id, owner=owner_header)
                key = (current.state.value, current.stage, current.progress)
                if key != last_key:
                    last_key = key
                    yield f"event: job\ndata: {json.dumps(current.model_dump(mode='json'))}\n\n"
                if current.state.value in {"SUCCEEDED", "FAILED", "CANCELLED"}:
                    break
                await asyncio.sleep(0.15)

        return StreamingResponse(
            _events(),
            media_type="text/event-stream",
            headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"},
        )

    @app.get("/jobs", tags=["jobs"])
    def list_jobs(
        limit: int = 50,
        owner_header: str | None = Depends(_owner_header),
        service: AnalystService = Depends(get_service),
    ):
        jobs = service.store.list_jobs(limit)
        if owner_header is not None:
            jobs = [j for j in jobs if j.owner == owner_header]
        return {"jobs": [job.model_dump() for job in jobs]}

    @app.post("/jobs/{job_id}/cancel", tags=["jobs"])
    def cancel_job(
        job_id: str,
        owner_header: str | None = Depends(_owner_header),
        service: AnalystService = Depends(get_service),
    ):
        return {"job": service.cancel_job(job_id, owner=owner_header)}

    # -- ML Studio: planning & catalog ----------------------------------

    @app.get("/ml/catalog", tags=["training"])
    def get_ml_catalog():
        from .ml import catalog as ml_catalog

        return {
            task: {
                "candidates": [
                    {"key": c.key, "label": c.label, "complexity": c.complexity}
                    for c in ml_catalog.candidates_for(task)
                ],
                "metrics": [
                    {"key": m.key, "label": m.label, "higher_is_better": m.higher_is_better}
                    for m in ml_catalog.metrics_for(task)
                ],
                "default_metric": ml_catalog.default_metric(task),
                "default_candidates": ml_catalog.default_candidates(task),
            }
            for task in ("classification", "regression")
        }

    @app.post("/training/preview", tags=["training"])
    def preview_training(
        request: TrainPreviewRequest,
        owner_header: str | None = Depends(_owner_header),
        ml: MLStudioService = Depends(get_ml_service),
    ):
        """Propose a typed training plan without training anything."""
        if owner_header is not None:
            dv = ml.get_version(request.dataset_version)
            if dv.owner != owner_header:
                raise HTTPException(status_code=403, detail="Cross-workspace dataset access denied.")
        return ml.propose(
            request.dataset_version,
            target=request.target,
            task=request.task,
            feature_columns=request.feature_columns,
            exclude_columns=request.exclude_columns,
            split_strategy=request.split_strategy,
            group_column=request.group_column,
            time_column=request.time_column,
            primary_metric=request.primary_metric,
            candidates=request.candidates,
            cv_folds=request.cv_folds,
            test_size=request.test_size,
            subgroup_column=request.subgroup_column,
            description=request.description,
        )

    @app.post("/training/validate", tags=["training"])
    def validate_training(
        request: TrainValidationRequest, ml: MLStudioService = Depends(get_ml_service)
    ):
        dv, issues = ml.validate(request.dataset_version, request.plan)
        return {
            "dataset_version": dv.id,
            "valid": not any(issue.is_error for issue in issues),
            "issues": [issue.model_dump() for issue in issues],
        }

    # -- ML Studio: training --------------------------------------------

    @app.post("/training", tags=["training"])
    def submit_training(
        request: TrainingRequest,
        background: BackgroundTasks,
        owner_header: str | None = Depends(_owner_header),
        ml: MLStudioService = Depends(get_ml_service),
    ):
        submission = ml.submit(
            request.dataset_version,
            plan=request.plan,
            target=request.target,
            task=request.task,
            primary_metric=request.primary_metric,
            candidates=request.candidates,
            split_strategy=request.split_strategy,
            group_column=request.group_column,
            time_column=request.time_column,
            cv_folds=request.cv_folds,
            test_size=request.test_size,
            subgroup_column=request.subgroup_column,
            feature_columns=request.feature_columns,
            exclude_columns=request.exclude_columns,
            owner=owner_header or request.owner,
        )
        if submission.job is None:
            proposal = submission.proposal
            return {
                "outcome": proposal.outcome if proposal else "abstain",
                "question": proposal.question if proposal else None,
                "reason": proposal.reason if proposal else None,
            }
        background.add_task(ml.run_job, submission.job.id)
        return {
            "outcome": "job",
            "job_id": submission.job.id,
            "train_run_id": submission.train_run_id,
            "state": submission.job.state.value,
        }

    @app.get("/trainings", tags=["training"])
    def list_trainings(limit: int = 50, ml: MLStudioService = Depends(get_ml_service)):
        return {"trainings": [run.model_dump() for run in ml.store.list_train_runs(limit)]}

    @app.get("/trainings/{run_id}", tags=["training"])
    def get_training(run_id: str, ml: MLStudioService = Depends(get_ml_service)):
        bundle = ml.get_training_bundle(run_id)
        return {
            "run": bundle["run"],
            "model": bundle["model"],
            "evidence": _training_evidence(bundle["run"]),
        }

    @app.get("/trainings/{run_id}/report", tags=["training"])
    def download_training_report(
        run_id: str,
        format: str = "md",
        ml: MLStudioService = Depends(get_ml_service),
    ):
        bundle = ml.get_training_bundle(run_id)
        run, model = bundle["run"], bundle["model"]
        if format == "json":
            return JSONResponse(
                content={
                    "run": run.model_dump(mode="json"),
                    "model": model.model_dump(mode="json") if model else None,
                    "evidence": _training_evidence(run),
                },
                headers={"content-disposition": f'attachment; filename="{run_id}.evidence.json"'},
            )
        return PlainTextResponse(
            content=_training_markdown_report(run, model),
            media_type="text/markdown; charset=utf-8",
            headers={"content-disposition": f'attachment; filename="{run_id}.evidence.md"'},
        )

    # -- ML Studio: model registry --------------------------------------

    @app.get("/models", tags=["models"])
    def list_models(limit: int = 50, ml: MLStudioService = Depends(get_ml_service)):
        return {"models": [model.model_dump() for model in ml.store.list_models(limit)]}

    @app.get("/models/{model_id}", tags=["models"])
    def get_model(model_id: str, ml: MLStudioService = Depends(get_ml_service)):
        return {"model": ml.get_model(model_id)}

    @app.delete("/models/{model_id}", tags=["models"])
    def delete_model(model_id: str, service: AnalystService = Depends(get_service)):
        return service.delete_model(model_id)

    @app.post("/models/{model_id}/predict", tags=["models"])
    def predict(
        model_id: str, request: PredictRequest, ml: MLStudioService = Depends(get_ml_service)
    ):
        return _predict(ml, model_id, request.rows)

    @app.post("/models/{model_id}/evaluate", tags=["models"])
    def evaluate_model(
        model_id: str,
        request: ModelEvaluateRequest,
        owner_header: str | None = Depends(_owner_header),
        ml: MLStudioService = Depends(get_ml_service),
    ):
        return _evaluate_model(
            ml,
            model_id,
            request.dataset_version,
            owner=owner_header,
            limit=request.limit,
        )

    @app.get("/models/{model_id}/download", tags=["models"])
    def download_model(model_id: str, ml: MLStudioService = Depends(get_ml_service)):
        """Download the registered pipeline artifact as a joblib file.

        Only a path recorded in the registry and living inside the configured
        models directory is served, so this never exposes an arbitrary file.
        """
        model = ml.get_model(model_id)
        path = _trusted_model_path(ml, model)
        return FileResponse(
            path, media_type="application/octet-stream", filename=model.model_file
        )

    @app.get("/models/{model_id}/card", tags=["models"])
    def download_model_card(model_id: str, ml: MLStudioService = Depends(get_ml_service)):
        """Download the model card (training context, metrics, caveats) as JSON."""
        model = ml.get_model(model_id)
        return JSONResponse(
            content=model.model_card,
            headers={
                "content-disposition": f'attachment; filename="{model.id}.card.json"'
            },
        )

    # -- Insights: planning ---------------------------------------------

    @app.post("/insights/preview", tags=["insights"])
    def preview_scan(
        request: ScanPreviewRequest, insights: InsightService = Depends(get_insight_service)
    ):
        """Propose a bounded scan plan without executing it."""
        return insights.propose(
            request.dataset_version,
            kinds=request.kinds,
            temporal_column=request.temporal_column,
            measure_columns=request.measure_columns,
            dimension_columns=request.dimension_columns,
            min_group_size=request.min_group_size,
            alpha=request.alpha,
            max_insights=request.max_insights,
            max_dimensions=request.max_dimensions,
            max_groups=request.max_groups,
            description=request.description,
        )

    @app.post("/insights/validate", tags=["insights"])
    def validate_scan(
        request: ScanValidationRequest,
        insights: InsightService = Depends(get_insight_service),
    ):
        dv, issues = insights.validate(request.dataset_version, request.plan)
        return {
            "dataset_version": dv.id,
            "valid": not any(issue.is_error for issue in issues),
            "issues": [issue.model_dump() for issue in issues],
        }

    # -- Insights: scanning ---------------------------------------------

    @app.post("/insights", tags=["insights"])
    def submit_scan(
        request: ScanRequest,
        background: BackgroundTasks,
        insights: InsightService = Depends(get_insight_service),
    ):
        submission = insights.submit(
            request.dataset_version,
            plan=request.plan,
            kinds=request.kinds,
            temporal_column=request.temporal_column,
            measure_columns=request.measure_columns,
            dimension_columns=request.dimension_columns,
            min_group_size=request.min_group_size,
            alpha=request.alpha,
            max_insights=request.max_insights,
            max_dimensions=request.max_dimensions,
            max_groups=request.max_groups,
            description=request.description,
            owner=request.owner,
        )
        if submission.job is None:
            proposal = submission.proposal
            return {
                "outcome": proposal.outcome if proposal else "abstain",
                "question": proposal.question if proposal else None,
                "reason": proposal.reason if proposal else None,
            }
        background.add_task(insights.run_job, submission.job.id)
        return {
            "outcome": "job",
            "job_id": submission.job.id,
            "insight_run_id": submission.insight_run_id,
            "state": submission.job.state.value,
        }

    @app.get("/insights", tags=["insights"])
    def list_scans(limit: int = 50, insights: InsightService = Depends(get_insight_service)):
        return {
            "runs": [run.model_dump() for run in insights.store.list_insight_runs(limit)]
        }

    @app.get("/insights/{run_id}", tags=["insights"])
    def get_scan(run_id: str, insights: InsightService = Depends(get_insight_service)):
        run = insights.get_run(run_id)
        return {"run": run, "evidence": _scan_evidence(run)}

    # -- Forecasting ----------------------------------------------------

    @app.post("/forecasts/preview", tags=["forecasts"])
    def preview_forecast(
        request: ForecastPreviewRequest,
        forecasts: ForecastService = Depends(get_forecast_service),
    ):
        """Propose a bounded forecast plan without executing it."""
        return forecasts.propose(
            request.dataset_version,
            temporal_column=request.temporal_column,
            measure_column=request.measure_column,
            aggregation=request.aggregation,
            time_grain=request.time_grain,
            horizon=request.horizon,
            season_length=request.season_length,
            backtest_folds=request.backtest_folds,
            interval_level=request.interval_level,
            candidates=request.candidates,
            description=request.description,
        )

    @app.post("/forecasts/validate", tags=["forecasts"])
    def validate_forecast(
        request: ForecastValidationRequest,
        forecasts: ForecastService = Depends(get_forecast_service),
    ):
        dv, issues = forecasts.validate(request.dataset_version, request.plan)
        return {
            "dataset_version": dv.id,
            "valid": not any(issue.is_error for issue in issues),
            "issues": [issue.model_dump() for issue in issues],
        }

    @app.post("/forecasts", tags=["forecasts"])
    def submit_forecast(
        request: ForecastRequest,
        background: BackgroundTasks,
        forecasts: ForecastService = Depends(get_forecast_service),
    ):
        submission = forecasts.submit(
            request.dataset_version,
            plan=request.plan,
            temporal_column=request.temporal_column,
            measure_column=request.measure_column,
            aggregation=request.aggregation,
            time_grain=request.time_grain,
            horizon=request.horizon,
            season_length=request.season_length,
            backtest_folds=request.backtest_folds,
            interval_level=request.interval_level,
            candidates=request.candidates,
            description=request.description,
            owner=request.owner,
        )
        if submission.job is None:
            proposal = submission.proposal
            return {
                "outcome": proposal.outcome if proposal else "abstain",
                "question": proposal.question if proposal else None,
                "reason": proposal.reason if proposal else None,
            }
        background.add_task(forecasts.run_job, submission.job.id)
        return {
            "outcome": "job",
            "job_id": submission.job.id,
            "forecast_run_id": submission.forecast_run_id,
            "state": submission.job.state.value,
        }

    @app.get("/forecasts", tags=["forecasts"])
    def list_forecasts(
        limit: int = 50, forecasts: ForecastService = Depends(get_forecast_service)
    ):
        return {
            "runs": [run.model_dump() for run in forecasts.store.list_forecast_runs(limit)]
        }

    @app.get("/forecasts/{run_id}", tags=["forecasts"])
    def get_forecast(run_id: str, forecasts: ForecastService = Depends(get_forecast_service)):
        run = forecasts.get_run(run_id)
        return {"run": run, "evidence": _forecast_evidence(run)}

    # -- Anomaly detection ----------------------------------------------

    @app.post("/anomalies/preview", tags=["anomalies"])
    def preview_anomaly(
        request: AnomalyPreviewRequest, anomalies: AnomalyService = Depends(get_anomaly_service)
    ):
        """Propose a bounded anomaly scan without executing it."""
        return anomalies.propose(
            request.dataset_version,
            column=request.column,
            method=request.method,
            threshold=request.threshold,
            group_by=request.group_by,
            limit=request.limit,
            description=request.description,
        )

    @app.post("/anomalies/validate", tags=["anomalies"])
    def validate_anomaly(
        request: AnomalyValidationRequest,
        anomalies: AnomalyService = Depends(get_anomaly_service),
    ):
        dv, issues = anomalies.validate(request.dataset_version, request.plan)
        return {
            "dataset_version": dv.id,
            "valid": not any(issue.is_error for issue in issues),
            "issues": [issue.model_dump() for issue in issues],
        }

    @app.post("/anomalies", tags=["anomalies"])
    def submit_anomaly(
        request: AnomalyRequest,
        background: BackgroundTasks,
        anomalies: AnomalyService = Depends(get_anomaly_service),
    ):
        submission = anomalies.submit(
            request.dataset_version,
            plan=request.plan,
            column=request.column,
            method=request.method,
            threshold=request.threshold,
            group_by=request.group_by,
            limit=request.limit,
            description=request.description,
            owner=request.owner,
        )
        if submission.job is None:
            proposal = submission.proposal
            return {
                "outcome": proposal.outcome if proposal else "abstain",
                "question": proposal.question if proposal else None,
                "reason": proposal.reason if proposal else None,
            }
        background.add_task(anomalies.run_job, submission.job.id)
        return {
            "outcome": "job",
            "job_id": submission.job.id,
            "anomaly_run_id": submission.anomaly_run_id,
            "state": submission.job.state.value,
        }

    @app.get("/anomalies", tags=["anomalies"])
    def list_anomalies(
        limit: int = 50, anomalies: AnomalyService = Depends(get_anomaly_service)
    ):
        return {"runs": [run.model_dump() for run in anomalies.store.list_anomaly_runs(limit)]}

    @app.get("/anomalies/{run_id}", tags=["anomalies"])
    def get_anomaly(run_id: str, anomalies: AnomalyService = Depends(get_anomaly_service)):
        run = anomalies.get_run(run_id)
        return {"run": run, "evidence": _anomaly_evidence(run)}

    # -- Clustering -----------------------------------------------------

    @app.post("/clusters/preview", tags=["clusters"])
    def preview_cluster(
        request: ClusterPreviewRequest, clusters: ClusterService = Depends(get_cluster_service)
    ):
        """Propose a bounded clustering without executing it."""
        return clusters.propose(
            request.dataset_version,
            features=request.features,
            n_clusters=request.n_clusters,
            description=request.description,
        )

    @app.post("/clusters/validate", tags=["clusters"])
    def validate_cluster(
        request: ClusterValidationRequest,
        clusters: ClusterService = Depends(get_cluster_service),
    ):
        dv, issues = clusters.validate(request.dataset_version, request.plan)
        return {
            "dataset_version": dv.id,
            "valid": not any(issue.is_error for issue in issues),
            "issues": [issue.model_dump() for issue in issues],
        }

    @app.post("/clusters", tags=["clusters"])
    def submit_cluster(
        request: ClusterRequest,
        background: BackgroundTasks,
        clusters: ClusterService = Depends(get_cluster_service),
    ):
        submission = clusters.submit(
            request.dataset_version,
            plan=request.plan,
            features=request.features,
            n_clusters=request.n_clusters,
            description=request.description,
            owner=request.owner,
        )
        if submission.job is None:
            proposal = submission.proposal
            return {
                "outcome": proposal.outcome if proposal else "abstain",
                "question": proposal.question if proposal else None,
                "reason": proposal.reason if proposal else None,
            }
        background.add_task(clusters.run_job, submission.job.id)
        return {
            "outcome": "job",
            "job_id": submission.job.id,
            "cluster_run_id": submission.cluster_run_id,
            "state": submission.job.state.value,
        }

    @app.get("/clusters", tags=["clusters"])
    def list_clusters(limit: int = 50, clusters: ClusterService = Depends(get_cluster_service)):
        return {"runs": [run.model_dump() for run in clusters.store.list_cluster_runs(limit)]}

    @app.get("/clusters/{run_id}", tags=["clusters"])
    def get_cluster(run_id: str, clusters: ClusterService = Depends(get_cluster_service)):
        run = clusters.get_run(run_id)
        return {"run": run, "evidence": _cluster_evidence(run)}

    # -- What-if scenarios ----------------------------------------------

    @app.post("/scenarios/preview", tags=["scenarios"])
    def preview_scenario(
        request: ScenarioPreviewRequest, scenarios: ScenarioService = Depends(get_scenario_service)
    ):
        """Propose a bounded scenario without executing it."""
        return scenarios.propose(
            request.dataset_version,
            measure_column=request.measure_column,
            aggregation=request.aggregation,
            group_by=request.group_by,
            adjustment=request.adjustment,
            limit=request.limit,
            description=request.description,
        )

    @app.post("/scenarios/validate", tags=["scenarios"])
    def validate_scenario(
        request: ScenarioValidationRequest,
        scenarios: ScenarioService = Depends(get_scenario_service),
    ):
        dv, issues = scenarios.validate(request.dataset_version, request.plan)
        return {
            "dataset_version": dv.id,
            "valid": not any(issue.is_error for issue in issues),
            "issues": [issue.model_dump() for issue in issues],
        }

    @app.post("/scenarios", tags=["scenarios"])
    def submit_scenario(
        request: ScenarioRequest,
        background: BackgroundTasks,
        scenarios: ScenarioService = Depends(get_scenario_service),
    ):
        submission = scenarios.submit(
            request.dataset_version,
            plan=request.plan,
            measure_column=request.measure_column,
            aggregation=request.aggregation,
            group_by=request.group_by,
            adjustment=request.adjustment,
            limit=request.limit,
            description=request.description,
            owner=request.owner,
        )
        if submission.job is None:
            proposal = submission.proposal
            return {
                "outcome": proposal.outcome if proposal else "abstain",
                "question": proposal.question if proposal else None,
                "reason": proposal.reason if proposal else None,
            }
        background.add_task(scenarios.run_job, submission.job.id)
        return {
            "outcome": "job",
            "job_id": submission.job.id,
            "scenario_run_id": submission.scenario_run_id,
            "state": submission.job.state.value,
        }

    @app.get("/scenarios", tags=["scenarios"])
    def list_scenarios(
        limit: int = 50, scenarios: ScenarioService = Depends(get_scenario_service)
    ):
        return {"runs": [run.model_dump() for run in scenarios.store.list_scenario_runs(limit)]}

    @app.get("/scenarios/{run_id}", tags=["scenarios"])
    def get_scenario(run_id: str, scenarios: ScenarioService = Depends(get_scenario_service)):
        run = scenarios.get_run(run_id)
        return {"run": run, "evidence": _scenario_evidence(run)}

    # -- Multi-table (join) ---------------------------------------------

    @app.post("/joins/preview", tags=["joins"])
    def preview_join(
        request: JoinPreviewRequest, joins: MultiTableService = Depends(get_join_service)
    ):
        """Propose a bounded join of two dataset versions without executing it."""
        return joins.propose(
            request.left_version,
            request.right_version,
            left_key=request.left_key,
            right_key=request.right_key,
            how=request.how,
            group_by=request.group_by,
            measure=request.measure,
            aggregation=request.aggregation,
            preview_limit=request.preview_limit,
            description=request.description,
        )

    @app.post("/joins/validate", tags=["joins"])
    def validate_join(
        request: JoinValidationRequest,
        joins: MultiTableService = Depends(get_join_service),
    ):
        left_dv, right_dv, issues = joins.validate(
            request.left_version, request.right_version, request.plan
        )
        return {
            "left_version": left_dv.id,
            "right_version": right_dv.id,
            "valid": not any(issue.is_error for issue in issues),
            "issues": [issue.model_dump() for issue in issues],
        }

    @app.post("/joins", tags=["joins"])
    def submit_join(
        request: JoinRequest,
        background: BackgroundTasks,
        joins: MultiTableService = Depends(get_join_service),
    ):
        submission = joins.submit(
            request.left_version,
            request.right_version,
            plan=request.plan,
            left_key=request.left_key,
            right_key=request.right_key,
            how=request.how,
            group_by=request.group_by,
            measure=request.measure,
            aggregation=request.aggregation,
            preview_limit=request.preview_limit,
            description=request.description,
            owner=request.owner,
        )
        if submission.job is None:
            proposal = submission.proposal
            return {
                "outcome": proposal.outcome if proposal else "abstain",
                "question": proposal.question if proposal else None,
                "reason": proposal.reason if proposal else None,
            }
        background.add_task(joins.run_job, submission.job.id)
        return {
            "outcome": "job",
            "job_id": submission.job.id,
            "join_run_id": submission.join_run_id,
            "state": submission.job.state.value,
        }

    @app.get("/joins", tags=["joins"])
    def list_joins(limit: int = 50, joins: MultiTableService = Depends(get_join_service)):
        return {"runs": [run.model_dump() for run in joins.store.list_join_runs(limit)]}

    @app.get("/joins/{run_id}", tags=["joins"])
    def get_join(run_id: str, joins: MultiTableService = Depends(get_join_service)):
        run = joins.get_run(run_id)
        return {"run": run, "evidence": _join_evidence(run)}

    # -- Dashboards / saved charts --------------------------------------

    @app.post("/dashboards", tags=["dashboards"])
    def create_dashboard(
        request: DashboardCreateRequest,
        dashboards: DashboardService = Depends(get_dashboard_service),
    ):
        return dashboards.create(
            request.name, description=request.description, owner=request.owner
        )

    @app.get("/dashboards", tags=["dashboards"])
    def list_dashboards(
        limit: int = 50, dashboards: DashboardService = Depends(get_dashboard_service)
    ):
        return {"dashboards": [d.model_dump() for d in dashboards.list(limit)]}

    @app.get("/dashboards/{dashboard_id}", tags=["dashboards"])
    def get_dashboard(
        dashboard_id: str, dashboards: DashboardService = Depends(get_dashboard_service)
    ):
        return dashboards.bundle(dashboard_id)

    @app.patch("/dashboards/{dashboard_id}", tags=["dashboards"])
    def update_dashboard(
        dashboard_id: str,
        request: DashboardUpdateRequest,
        dashboards: DashboardService = Depends(get_dashboard_service),
    ):
        return dashboards.update(
            dashboard_id, name=request.name, description=request.description
        )

    @app.delete("/dashboards/{dashboard_id}", tags=["dashboards"])
    def delete_dashboard(
        dashboard_id: str, dashboards: DashboardService = Depends(get_dashboard_service)
    ):
        return {"deleted": dashboards.delete(dashboard_id)}

    @app.post("/dashboards/{dashboard_id}/items", tags=["dashboards"])
    def add_dashboard_item(
        dashboard_id: str,
        request: DashboardItemRequest,
        dashboards: DashboardService = Depends(get_dashboard_service),
    ):
        """Pin an executed analysis onto a dashboard as a chart."""
        return dashboards.add_item(
            dashboard_id,
            analysis_id=request.analysis_id,
            title=request.title,
            note=request.note,
            chart=request.chart,
        )

    @app.patch("/dashboards/{dashboard_id}/items/{item_id}", tags=["dashboards"])
    def edit_dashboard_item(
        dashboard_id: str,
        item_id: str,
        request: DashboardItemEditRequest,
        dashboards: DashboardService = Depends(get_dashboard_service),
    ):
        """Edit one pinned chart's presentation; the numbers never change."""
        return dashboards.edit_item(
            dashboard_id,
            item_id,
            chart=request.chart,
            title=request.title,
            note=request.note,
        )

    @app.delete("/dashboards/{dashboard_id}/items/{item_id}", tags=["dashboards"])
    def remove_dashboard_item(
        dashboard_id: str,
        item_id: str,
        dashboards: DashboardService = Depends(get_dashboard_service),
    ):
        return dashboards.remove_item(dashboard_id, item_id)

    dist = Path(__file__).resolve().parents[1] / "web" / "dist"
    if (dist / "index.html").is_file():
        app.mount("/", StaticFiles(directory=str(dist), html=True), name="web")

    return _APIPrefixMiddleware(app)


def _scan_evidence(run) -> dict[str, Any]:
    return {
        "dataset_version": run.dataset_version,
        "dataset_hash": run.dataset_hash,
        "plan_hash": run.plan_hash,
        "manifest": run.manifest.model_dump() if run.manifest else None,
        "queries": run.queries,
        "warnings": run.warnings,
        "library_versions": run.library_versions,
    }


def _training_evidence(run) -> dict[str, Any]:
    return {
        "dataset_version": run.dataset_version,
        "dataset_hash": run.dataset_hash,
        "plan_hash": run.plan_hash,
        "selected": run.selected,
        "primary_metric": run.primary_metric,
        "test_metrics": run.test_metrics,
        "baseline_metrics": run.baseline_metrics,
        "cv_test_gap": run.cv_test_gap,
        "calibration_ece": run.calibration.ece if run.calibration else None,
        "split": run.split.model_dump() if run.split else None,
        "warnings": run.warnings,
        "library_versions": run.library_versions,
    }


def _forecast_evidence(run) -> dict[str, Any]:
    return {
        "dataset_version": run.dataset_version,
        "dataset_hash": run.dataset_hash,
        "plan_hash": run.plan_hash,
        "manifest": run.manifest.model_dump() if run.manifest else None,
        "leaderboard": [score.model_dump() for score in run.leaderboard],
        "backtest": [fold.model_dump() for fold in run.backtest],
        "queries": run.queries,
        "warnings": run.warnings,
        "library_versions": run.library_versions,
    }


def _anomaly_evidence(run) -> dict[str, Any]:
    return {
        "dataset_version": run.dataset_version,
        "dataset_hash": run.dataset_hash,
        "plan_hash": run.plan_hash,
        "manifest": run.manifest.model_dump() if run.manifest else None,
        "queries": run.queries,
        "warnings": run.warnings,
        "library_versions": run.library_versions,
    }


def _cluster_evidence(run) -> dict[str, Any]:
    return {
        "dataset_version": run.dataset_version,
        "dataset_hash": run.dataset_hash,
        "plan_hash": run.plan_hash,
        "manifest": run.manifest.model_dump() if run.manifest else None,
        "k_candidates": [score.model_dump() for score in run.k_candidates],
        "queries": run.queries,
        "warnings": run.warnings,
        "library_versions": run.library_versions,
    }


def _scenario_evidence(run) -> dict[str, Any]:
    return {
        "dataset_version": run.dataset_version,
        "dataset_hash": run.dataset_hash,
        "plan_hash": run.plan_hash,
        "manifest": run.manifest.model_dump() if run.manifest else None,
        "queries": run.queries,
        "warnings": run.warnings,
        "library_versions": run.library_versions,
    }


def _join_evidence(run) -> dict[str, Any]:
    return {
        "dataset_version": run.dataset_version,
        "dataset_hash": run.dataset_hash,
        "left_version": run.left_version,
        "right_version": run.right_version,
        "plan_hash": run.plan_hash,
        "manifest": run.manifest.model_dump() if run.manifest else None,
        "queries": run.queries,
        "warnings": run.warnings,
        "library_versions": run.library_versions,
    }


def _trusted_model_path(ml: MLStudioService, model) -> Path:
    """Resolve a registered artifact, refusing anything outside the models dir.

    The registry records an absolute path; loading or serving it is only safe if
    it still lives under the configured models directory.
    """
    models_dir = ml.settings.models_dir.resolve()
    path = Path(model.pipeline_path).resolve()
    if models_dir not in path.parents or not path.exists():
        raise HTTPException(
            status_code=409, detail="The registered model artifact is missing or untrusted."
        )
    return path


def _predict(ml: MLStudioService, model_id: str, rows: list[dict[str, Any]]) -> dict[str, Any]:
    """Score rows with a model PRISM itself registered.

    Only artifacts recorded in the registry are loaded, and only from the
    configured models directory, so this never loads an arbitrary pickle.
    """
    import joblib
    import pandas as pd

    model = ml.get_model(model_id)
    if not rows:
        raise HTTPException(status_code=422, detail="Provide at least one row to score.")
    if len(rows) > ml.settings.ml_max_rows:
        raise HTTPException(
            status_code=413,
            detail=f"Too many rows: {len(rows):,} (limit {ml.settings.ml_max_rows:,}).",
        )

    path = _trusted_model_path(ml, model)
    pipeline = joblib.load(path)
    frame = pd.DataFrame(
        [[row.get(name) for name in model.feature_names] for row in rows],
        columns=model.feature_columns,
    )
    predictions = pipeline.predict(frame)
    payload: dict[str, Any] = {
        "model_id": model.id,
        "task": model.task,
        "target": model.target_name,
        "predictions": [None if pd.isna(value) else value for value in predictions.tolist()],
    }
    if hasattr(pipeline, "predict_proba") and model.classes:
        probabilities = pipeline.predict_proba(frame)
        payload["probabilities"] = [
            {label: round(float(p), 6) for label, p in zip(model.classes, proba)}
            for proba in probabilities
        ]
    return payload


def _evaluate_model(
    ml: MLStudioService,
    model_id: str,
    dataset_version: str,
    *,
    owner: str | None = None,
    limit: int | None = None,
) -> dict[str, Any]:
    """Evaluate a registered pipeline against an immutable dataset snapshot."""
    import joblib
    from .ml.trainer import evaluate_model_on_version

    model = ml.get_model(model_id)
    dv = ml.get_version(dataset_version, owner=owner)
    path = _trusted_model_path(ml, model)
    pipeline = joblib.load(path)
    return evaluate_model_on_version(model, pipeline, dv, ml.settings, limit=limit)


def _evidence_summary(result) -> dict[str, Any] | None:
    if result is None:
        return None
    return {
        "dataset_version": result.dataset_version,
        "dataset_hash": result.dataset_hash,
        "plan_hash": result.plan_hash,
        "sql": result.sql,
        "row_count": result.row_count,
        "truncated": result.truncated,
        "filters_applied": result.filters_applied,
        "units": result.units,
        "warnings": result.warnings,
    }


_DEMOS = [
    {
        "slug": "sales",
        "filename": "sample_sales.csv",
        "title": "Retail Sales (sample_sales)",
        "domain": "Retail Sales",
        "workflow": "analyst",
        "description": "12,320 orders across regions, channels, categories, units, revenue & profit.",
        "starter_question": "Which region contributed most to the October-to-November revenue decline?",
        "suggested_target": "revenue",
    },
    {
        "slug": "churn",
        "filename": "customer_churn.csv",
        "title": "Customer Churn",
        "domain": "Customer Retention",
        "workflow": "ml",
        "description": "600 subscription accounts with tenure, support tickets, monthly spend & churn label.",
        "starter_question": "Show churn count by contract_type",
        "suggested_target": "churned",
    },
    {
        "slug": "housing",
        "filename": "housing_regression.csv",
        "title": "Property Valuation",
        "domain": "Regression Benchmark",
        "workflow": "ml",
        "description": "600 property listings with area_sqft, bedrooms, age_years, neighborhood & price.",
        "starter_question": "Show average price by neighborhood",
        "suggested_target": "price",
    },
]


def _available_demos() -> list[dict[str, str]]:
    data_dir = Path(__file__).resolve().parents[1] / "data"
    return [d for d in _DEMOS if (data_dir / d["filename"]).is_file()]


def _find_demo(slug: str) -> dict[str, str] | None:
    return next((d for d in _DEMOS if d["slug"] == slug), None)


def _analysis_markdown_report(analysis, result) -> str:
    lines = [
        f"# PRISM Analysis Evidence Report — {analysis.id}",
        "",
        f"- **Dataset Version:** `{analysis.dataset_version}`",
        f"- **Plan Hash:** `{analysis.plan_hash}`",
        f"- **Source Question:** {analysis.source_question or '(direct typed plan)'}",
        f"- **Created At:** `{analysis.created_at.isoformat()}`",
    ]
    if analysis.plan and (metric := analysis.plan.metric):
        lines.extend([f"- **Shared metric:** {metric.name} (revision {metric.revision})",
                      f"- **Formula:** {metric.formula()} · {metric.unit}",
                      f"- **Reporting date:** {metric.date_column or 'unspecified'}",
                      "- **Null policy:** missing base values are excluded; missing adjustments count as zero."])
    if result is not None:
        lines.extend(
            [
                f"- **Dataset SHA-256:** `{result.dataset_hash}`",
                f"- **Rows Returned:** {result.row_count}{' (truncated)' if result.truncated else ''}",
                f"- **Filters Applied:** {', '.join(result.filters_applied) if result.filters_applied else 'None'}",
            ]
        )
    if analysis.chart is not None:
        lines.extend(
            [
                "",
                "## Chart Specification",
                f"- **Title:** {analysis.chart.title}",
                f"- **Type:** `{analysis.chart.type}`",
                f"- **Rationale:** {analysis.chart.rationale}",
            ]
        )
    if analysis.explanation:
        lines.extend(["", "## Grounded Explanation", analysis.explanation])
    if result is not None and result.sql:
        lines.extend(["", "## Executed Parameterized SQL", "```sql", result.sql, "```"])
    if result is not None and result.rows:
        lines.extend(["", "## Executed Rows (Preview up to 50 rows)", ""])
        cols = [str(c).replace("|", "\\|") for c in result.columns]
        lines.append("| " + " | ".join(cols) + " |")
        lines.append("| " + " | ".join("---" for _ in cols) + " |")
        for row in result.rows[:50]:
            cells = [str(v if v is not None else "—").replace("|", "\\|") for v in row]
            lines.append("| " + " | ".join(cells) + " |")
    if analysis.warnings or (result and result.warnings):
        lines.extend(["", "## Warnings"])
        for w in dict.fromkeys([*analysis.warnings, *(result.warnings if result else [])]):
            lines.append(f"- {w}")
    return "\n".join(lines) + "\n"


def _training_markdown_report(run, model) -> str:
    lines = [
        f"# PRISM ML Experiment Evidence Report — {run.id}",
        "",
        f"- **Task:** `{run.task}`",
        f"- **Target:** `{run.target_name}` (`{run.target_column}`)",
        f"- **Dataset Version:** `{run.dataset_version}`",
        f"- **Dataset SHA-256:** `{run.dataset_hash}`",
        f"- **Plan Hash:** `{run.plan_hash}`",
        f"- **Selected Model:** `{run.selected}`",
        f"- **Primary Metric:** `{run.primary_metric}`",
    ]
    if run.split:
        lines.extend(
            [
                f"- **Split Strategy:** `{run.split.strategy}` ({run.split.train_rows} train / {run.split.test_rows} test)",
                f"- **Train / Test Hashes:** `{run.split.train_hash}` / `{run.split.test_hash}`",
            ]
        )
    if run.explanation:
        lines.extend(["", "## Grounded Summary", run.explanation])
    lines.extend(["", "## Holdout Test Metrics vs Dummy Baseline", "", "| Metric | Model | Baseline |", "| --- | --- | --- |"])
    for k, v in run.test_metrics.items():
        b = run.baseline_metrics.get(k)
        lines.append(f"| {k} | {v} | {b} |")
    if run.cv_test_gap is not None:
        lines.append(f"\n- **CV-to-Holdout Generalization Gap ({run.primary_metric}):** `{run.cv_test_gap}`")
    if run.calibration is not None and run.calibration.ece is not None:
        lines.append(f"- **Probability Calibration ECE:** `{run.calibration.ece}`")
    lines.extend(["", "## Cross-Validation Leaderboard", "", "| Candidate | CV Mean | CV Std | Fit (s) | Selected |", "| --- | --- | --- | --- | --- |"])
    for c in run.leaderboard:
        lines.append(f"| {c.label} | {c.cv_mean} | {c.cv_std} | {c.fit_seconds} | {'YES' if c.selected else ''} |")
    if model:
        lines.extend(["", f"## Registered Artifact: `{model.id}`", f"- Intended Use: {model.model_card.get('intended_use', '')}"])
    if run.warnings:
        lines.extend(["", "## Warnings"])
        for w in run.warnings:
            lines.append(f"- {w}")
    return "\n".join(lines) + "\n"


app = build_app()
