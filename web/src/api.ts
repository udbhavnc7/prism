import type {
  AnalysisBundle,
  RefreshPolicy, RefreshStatus, RefreshRun,
  Investigation, InvestigationDraft, InvestigationOptions,
  MetricDraft, MetricDefinition, MetricEvaluationResponse, LibraryMetric,
  SavedAnalysis,
  Comparison,
  ReplayPreview,
  AnalysisPlan,
  AnomalyBundle,
  AnomalyPreviewRequest,
  AnomalyProposal,
  AnomalySubmitRequest,
  AnomalySubmitResponse,
  ClusterBundle,
  ClusterPreviewRequest,
  ClusterProposal,
  ClusterSubmitRequest,
  ClusterSubmitResponse,
  ColumnProfile,
  Dashboard,
  DashboardBundle,
  DashboardCreateRequest,
  DashboardItemEditRequest,
  DashboardItemRequest,
  DashboardUpdateRequest,
  DatasetRowsPreview,
  DatasetSummary,
  DatasetVersion,
  DemoDataset,
  ForecastBundle,
  ForecastPreviewRequest,
  ForecastProposal,
  ForecastSubmitRequest,
  ForecastSubmitResponse,
  Health,
  InsightScanProposal,
  JobPayload,
  JobInfo,
  JoinBundle,
  JoinPreviewRequest,
  JoinProposal,
  JoinSubmitRequest,
  JoinSubmitResponse,
  MLCatalog,
  ModelEvaluateResponse,
  ModelVersion,
  PlanContextPreview,
  PlannerResult,
  PlanValidationResponse,
  PredictResponse,
  ScenarioBundle,
  ScenarioPreviewRequest,
  ScenarioProposal,
  ScenarioSubmitRequest,
  ScenarioSubmitResponse,
  ScanBundle,
  ScanSubmitRequest,
  ScanSubmitResponse,
  SubmitRequest,
  SubmitResponse,
  SystemStatus,
  TrainPlanProposal,
  TrainRun,
  TrainSubmitRequest,
  TrainSubmitResponse,
  TrainingBundle,
} from "./types";

const BASE: string = import.meta.env.VITE_API_BASE ?? "/api";

export class ApiError extends Error {
  status: number;
  issues?: unknown[];

  constructor(message: string, status: number, issues?: unknown[]) {
    super(message);
    this.name = "ApiError";
    this.status = status;
    this.issues = issues;
  }
}

async function request<T>(path: string, init?: RequestInit): Promise<T> {
  const response = await fetch(`${BASE}${path}`, init);
  const text = await response.text();
  let body: unknown = null;
  if (text) {
    try {
      body = JSON.parse(text);
    } catch {
      body = text;
    }
  }
  if (!response.ok) {
    const record = body as Record<string, unknown> | null;
    const detail = record?.detail;
    const message =
      typeof detail === "string"
        ? detail
        : typeof body === "string"
          ? body
          : `Request failed (${response.status})`;
    throw new ApiError(message, response.status, record?.issues as unknown[] | undefined);
  }
  return body as T;
}

function json(method: string, payload: unknown): RequestInit {
  return {
    method,
    headers: { "content-type": "application/json" },
    body: JSON.stringify(payload),
  };
}

const refreshUrl = (dataset: string) => `/datasets/${encodeURIComponent(dataset)}/refresh`;

const investigationUrl = (replay: string) => `/analyses/${encodeURIComponent(replay)}/investigations`;

export const api = {
  investigationOptions: (id: string) => request<InvestigationOptions>(investigationUrl(id)),
  investigate: (id: string, draft: InvestigationDraft) => request<Investigation & { id: number; title: string }>(investigationUrl(id), json("POST", draft)),
  investigation: (id: string, report: number) => request<Investigation>(investigationUrl(id) + "/" + report),
  refreshStatus: (dataset: string) => request<RefreshStatus>(refreshUrl(dataset)),
  saveRefresh: (dataset: string, policy: RefreshPolicy) => request<RefreshStatus>(refreshUrl(dataset), json("PUT", policy)),
  runRefresh: (dataset: string) => request<RefreshRun>(refreshUrl(dataset), { method: "POST" }),
  health: () => request<Health>("/health"),
  systemStatus: () => request<SystemStatus>("/system/status"),
  listDatasets: () => request<{ datasets: DatasetSummary[] }>("/datasets"),
  demoDatasets: () => request<{ demos: DemoDataset[] }>("/datasets/demos"),
  loadDemo: (slug: string) =>
    request<DatasetVersion>(`/datasets/demo/${encodeURIComponent(slug)}`, { method: "POST" }),
  deleteDataset: (datasetId: string) =>
    request<{ deleted: string; versions_removed: number }>(
      `/datasets/${encodeURIComponent(datasetId)}`,
      { method: "DELETE" },
    ),
  versions: (datasetId: string) =>
    request<{ versions: DatasetVersion[] }>(
      `/datasets/${encodeURIComponent(datasetId)}/versions`,
    ),
  previewRows: (versionId: string, offset = 0, limit = 50) =>
    request<DatasetRowsPreview>(
      `/versions/${encodeURIComponent(versionId)}/rows?offset=${offset}&limit=${limit}`,
    ),
  columnProfile: (versionId: string, columnId: string) =>
    request<ColumnProfile>(
      `/versions/${encodeURIComponent(versionId)}/columns/${encodeURIComponent(columnId)}/profile`,
    ),
  exportVersionUrl: (versionId: string, format: "csv" | "parquet" = "csv") =>
    `${BASE}/versions/${encodeURIComponent(versionId)}/export?format=${format}`,
  patchColumn: (versionId: string, columnId: string, payload: { dtype?: string; role?: string }) =>
    request<DatasetVersion>(
      `/versions/${encodeURIComponent(versionId)}/columns/${encodeURIComponent(columnId)}`,
      json("PATCH", payload),
    ),
  version: (id: string) => request<DatasetVersion>(`/versions/${encodeURIComponent(id)}`),
  upload: (file: File, datasetId?: string) => {
    const form = new FormData();
    form.append("file", file);
    if (datasetId) form.append("dataset_id", datasetId);
    return request<DatasetVersion>("/datasets", { method: "POST", body: form });
  },
  planContext: (datasetVersion: string) =>
    request<PlanContextPreview>(`/plans/context/${encodeURIComponent(datasetVersion)}`),
  preview: (datasetVersion: string, question: string) =>
    request<PlannerResult>(
      "/plans/preview",
      json("POST", { dataset_version: datasetVersion, question }),
    ),
  validatePlan: (datasetVersion: string, plan: AnalysisPlan) =>
    request<PlanValidationResponse>(
      "/plans/validate",
      json("POST", { dataset_version: datasetVersion, plan }),
    ),
  submit: (payload: SubmitRequest) =>
    request<SubmitResponse>("/analyses", json("POST", payload)),
  job: (jobId: string) => request<JobPayload>(`/jobs/${encodeURIComponent(jobId)}`),
  jobs: (limit = 25) => request<{ jobs: JobInfo[] }>(`/jobs?limit=${limit}`),
  jobEventsUrl: (jobId: string) => `${BASE}/jobs/${encodeURIComponent(jobId)}/events`,
  cancelJob: (jobId: string) =>
    request<{ job: JobPayload["job"] }>(`/jobs/${encodeURIComponent(jobId)}/cancel`, {
      method: "POST",
    }),
  metrics: (version?: string) => request<{metrics: LibraryMetric[]}>(
    "/metrics" + (version ? "?dataset_version=" + encodeURIComponent(version) : "")),
  metricRevisions: (metricId: string) =>
    request<{ revisions: (MetricDefinition & { formula: string })[] }>(
      `/metrics/${encodeURIComponent(metricId)}/revisions`,
    ),
  evaluateMetric: (
    metricId: string,
    payload: { dataset_version: string; revision?: number | null; group_by?: string | null; time_grain?: string | null },
  ) =>
    request<MetricEvaluationResponse>(
      `/metrics/${encodeURIComponent(metricId)}/evaluate`,
      json("POST", payload),
    ),
  saveMetric: (draft: MetricDraft, version: string, existing?: MetricDefinition) =>
    request<MetricDefinition>(existing ? `/metrics/${encodeURIComponent(existing.id)}?expected_revision=${existing.revision}` : "/metrics",
      json(existing ? "PUT" : "POST", { ...draft, dataset_version: version })),
  savedAnalyses: (offset = 0) =>
    request<{ analyses: SavedAnalysis[]; has_more: boolean }>(`/analyses?offset=${offset}`),
  replayPreview: (id: string, target: string) =>
    request<ReplayPreview>(`/analyses/${encodeURIComponent(id)}/replay-preview?dataset_version=${encodeURIComponent(target)}`),
  replay: (id: string, target: string) =>
    request<{ analysis_id: string; job_id: string }>(`/analyses/${encodeURIComponent(id)}/replay`, json("POST", { dataset_version: target })),
  comparison: (id: string, offset: number, includeUnchanged: boolean) =>
    request<Comparison>(`/analyses/${encodeURIComponent(id)}/comparison?offset=${offset}&include_unchanged=${includeUnchanged}`),
  analysis: (analysisId: string) =>
    request<AnalysisBundle>(`/analyses/${encodeURIComponent(analysisId)}`),
  analysisReportUrl: (analysisId: string, format: "md" | "json" = "md") =>
    `${BASE}/analyses/${encodeURIComponent(analysisId)}/report?format=${format}`,

  mlCatalog: () => request<MLCatalog>("/ml/catalog"),
  previewTraining: (payload: {
    dataset_version: string;
    target: string;
    task?: string | null;
    feature_columns?: string[] | null;
    exclude_columns?: string[] | null;
    split_strategy?: string | null;
    group_column?: string | null;
    time_column?: string | null;
    primary_metric?: string | null;
    candidates?: string[] | null;
    cv_folds?: number | null;
    test_size?: number | null;
    subgroup_column?: string | null;
  }) => request<TrainPlanProposal>("/training/preview", json("POST", payload)),
  submitTraining: (payload: TrainSubmitRequest) =>
    request<TrainSubmitResponse>("/training", json("POST", payload)),
  trainings: () => request<{ trainings: TrainRun[] }>("/trainings"),
  training: (runId: string) =>
    request<TrainingBundle>(`/trainings/${encodeURIComponent(runId)}`),
  trainingReportUrl: (runId: string, format: "md" | "json" = "md") =>
    `${BASE}/trainings/${encodeURIComponent(runId)}/report?format=${format}`,
  models: () => request<{ models: ModelVersion[] }>("/models"),
  model: (modelId: string) =>
    request<{ model: ModelVersion }>(`/models/${encodeURIComponent(modelId)}`),
  deleteModel: (modelId: string) =>
    request<{ deleted: string }>(`/models/${encodeURIComponent(modelId)}`, {
      method: "DELETE",
    }),
  predict: (modelId: string, rows: Record<string, unknown>[]) =>
    request<PredictResponse>(
      `/models/${encodeURIComponent(modelId)}/predict`,
      json("POST", { rows }),
    ),
  evaluateModel: (modelId: string, payload: { dataset_version: string; limit?: number }) =>
    request<ModelEvaluateResponse>(
      `/models/${encodeURIComponent(modelId)}/evaluate`,
      json("POST", payload),
    ),
  /** Absolute URL for downloading the registered pipeline artifact. */
  modelDownloadUrl: (modelId: string) =>
    `${BASE}/models/${encodeURIComponent(modelId)}/download`,
  /** Absolute URL for downloading the model card as JSON. */
  modelCardUrl: (modelId: string) =>
    `${BASE}/models/${encodeURIComponent(modelId)}/card`,

  previewScan: (payload: { dataset_version: string } & Partial<ScanSubmitRequest>) =>
    request<InsightScanProposal>("/insights/preview", json("POST", payload)),
  submitScan: (payload: ScanSubmitRequest) =>
    request<ScanSubmitResponse>("/insights", json("POST", payload)),
  scans: () => request<{ runs: ScanBundle["run"][] }>("/insights"),
  scan: (runId: string) =>
    request<ScanBundle>(`/insights/${encodeURIComponent(runId)}`),

  previewForecast: (payload: ForecastPreviewRequest) =>
    request<ForecastProposal>("/forecasts/preview", json("POST", payload)),
  submitForecast: (payload: ForecastSubmitRequest) =>
    request<ForecastSubmitResponse>("/forecasts", json("POST", payload)),
  forecasts: () => request<{ runs: ForecastBundle["run"][] }>("/forecasts"),
  forecast: (runId: string) =>
    request<ForecastBundle>(`/forecasts/${encodeURIComponent(runId)}`),

  previewAnomaly: (payload: AnomalyPreviewRequest) =>
    request<AnomalyProposal>("/anomalies/preview", json("POST", payload)),
  submitAnomaly: (payload: AnomalySubmitRequest) =>
    request<AnomalySubmitResponse>("/anomalies", json("POST", payload)),
  anomalies: () => request<{ runs: AnomalyBundle["run"][] }>("/anomalies"),
  anomaly: (runId: string) =>
    request<AnomalyBundle>(`/anomalies/${encodeURIComponent(runId)}`),

  previewCluster: (payload: ClusterPreviewRequest) =>
    request<ClusterProposal>("/clusters/preview", json("POST", payload)),
  submitCluster: (payload: ClusterSubmitRequest) =>
    request<ClusterSubmitResponse>("/clusters", json("POST", payload)),
  clusters: () => request<{ runs: ClusterBundle["run"][] }>("/clusters"),
  cluster: (runId: string) =>
    request<ClusterBundle>(`/clusters/${encodeURIComponent(runId)}`),

  previewScenario: (payload: ScenarioPreviewRequest) =>
    request<ScenarioProposal>("/scenarios/preview", json("POST", payload)),
  submitScenario: (payload: ScenarioSubmitRequest) =>
    request<ScenarioSubmitResponse>("/scenarios", json("POST", payload)),
  scenarios: () => request<{ runs: ScenarioBundle["run"][] }>("/scenarios"),
  scenario: (runId: string) =>
    request<ScenarioBundle>(`/scenarios/${encodeURIComponent(runId)}`),

  previewJoin: (payload: JoinPreviewRequest) =>
    request<JoinProposal>("/joins/preview", json("POST", payload)),
  submitJoin: (payload: JoinSubmitRequest) =>
    request<JoinSubmitResponse>("/joins", json("POST", payload)),
  joins: () => request<{ runs: JoinBundle["run"][] }>("/joins"),
  join: (runId: string) => request<JoinBundle>(`/joins/${encodeURIComponent(runId)}`),

  dashboards: () => request<{ dashboards: Dashboard[] }>("/dashboards"),
  dashboard: (dashboardId: string) =>
    request<DashboardBundle>(`/dashboards/${encodeURIComponent(dashboardId)}`),
  createDashboard: (payload: DashboardCreateRequest) =>
    request<Dashboard>("/dashboards", json("POST", payload)),
  updateDashboard: (dashboardId: string, payload: DashboardUpdateRequest) =>
    request<Dashboard>(
      `/dashboards/${encodeURIComponent(dashboardId)}`,
      json("PATCH", payload),
    ),
  deleteDashboard: (dashboardId: string) =>
    request<{ deleted: boolean }>(`/dashboards/${encodeURIComponent(dashboardId)}`, {
      method: "DELETE",
    }),
  addDashboardItem: (dashboardId: string, payload: DashboardItemRequest) =>
    request<DashboardBundle>(
      `/dashboards/${encodeURIComponent(dashboardId)}/items`,
      json("POST", payload),
    ),
  editDashboardItem: (
    dashboardId: string,
    itemId: string,
    payload: DashboardItemEditRequest,
  ) =>
    request<DashboardBundle>(
      `/dashboards/${encodeURIComponent(dashboardId)}/items/${encodeURIComponent(itemId)}`,
      json("PATCH", payload),
    ),
  removeDashboardItem: (dashboardId: string, itemId: string) =>
    request<DashboardBundle>(
      `/dashboards/${encodeURIComponent(dashboardId)}/items/${encodeURIComponent(itemId)}`,
      { method: "DELETE" },
    ),
};
