export type ColumnType =
  | "integer"
  | "float"
  | "boolean"
  | "date"
  | "datetime"
  | "string";

export type ColumnRole = "dimension" | "measure" | "temporal" | "identifier";

export interface SemanticColumn {
  id: string;
  name: string;
  dtype: ColumnType;
  role: ColumnRole;
  nullable: boolean;
  null_count: number;
  distinct_count: number | null;
  min_value: unknown;
  max_value: unknown;
  sample_values: unknown[];
  notes: string[];
  pii_type?: string | null;
}

export type CsvSeparator = "," | ";" | "\t" | "|";

export interface DatasetVersion {
  id: string;
  dataset_id: string;
  version: number;
  content_hash: string;
  parquet_path: string;
  rows: number;
  size_bytes: number;
  columns: SemanticColumn[];
  created_at: string;
  warnings: string[];
  csv_separator?: CsvSeparator | null;
}

export interface DatasetRowsPreview {
  dataset_version: string;
  columns: string[];
  rows: unknown[][];
  total_rows: number;
  offset: number;
  limit: number;
}

export interface InvestigationBranch {
  dimension: string;
  value: string | number | boolean | null;
}
export interface InvestigationDraft {
  dimension: string;
  branch: InvestigationBranch | null;
  note: string;
}
export interface Investigation extends InvestigationDraft {
  metric: string;
  delta: string;
  before: string;
  after: string;
  residual: string;
  rows: { key: InvestigationBranch["value"]; before: string; after: string; delta: string; share: string | null }[];
  created: string;
  evidence: { dataset_version: string; dataset_hash: string; plan_hash: string; sql: string; params: unknown[] }[];
  filters: unknown[];
}
export interface InvestigationOptions {
  reason: string | null;
  dimensions: { id: string; name: string }[];
  saved: { id: number; title: string }[];
}

export interface RefreshPolicy {
  source: string;
  interval_minutes: number;
  unique_key: string | null;
  required: string[];
  date_column: string | null;
  max_age_hours: number;
}

export interface RefreshRun {
  source: string;
  started: number;
  trigger: string;
  status: "accepted" | "rejected" | "unchanged";
  issues: string[];
  rows?: number;
  version: string;
}

export interface RefreshStatus {
  sources: string[];
  latest: string;
  busy: boolean;
  due: number | null;
  policy: RefreshPolicy | null;
  runs: RefreshRun[];
}

export interface DatasetSummary {
  dataset_id: string;
  name: string;
  created_at: string;
  version_count: number;
  latest_version: number;
}

export interface Aggregation {
  column: string;
  func: string;
  alias: string | null;
}

export interface Filter {
  column: string;
  op: string;
  value?: unknown;
  values?: unknown[] | null;
}

export interface Sort {
  column: string;
  direction: "asc" | "desc";
}

export interface PeriodSpec {
  start: string | null;
  end: string | null;
  label: string | null;
}

export interface PeriodComparison {
  temporal_column: string;
  period_a: PeriodSpec;
  period_b: PeriodSpec;
  metric_aggregations: Aggregation[];
  group_by: string[];
}

export type MetricKind = "additive" | "ratio" | "mean";

export interface MetricDraft {
  name: string;
  unit: string;
  kind?: MetricKind;
  base_column: string;
  adjustments: { operation: "add" | "subtract"; column: string }[];
  denominator_column?: string | null;
  denominator_adjustments?: { operation: "add" | "subtract"; column: string }[];
  scale?: number;
  date_column: string | null;
}
export interface MetricDefinition extends MetricDraft {
  id: string;
  revision: number;
  headers: Record<string, string>;
}
export interface LibraryMetric extends MetricDefinition {
  formula: string;
  issues: { message: string }[];
}
export interface MetricEvaluationResponse {
  metric: MetricDefinition;
  formula: string;
  dataset_version: string;
  valid: boolean;
  issues: ValidationIssue[];
  overall_value: number | null;
  overall_sql: string | null;
  breakdown: {
    columns: string[];
    rows: unknown[][];
    row_count: number;
    truncated: boolean;
    sql: string;
  } | null;
}

export interface AnalysisPlan {
  metric?: MetricDefinition | null;
  dataset_version: string;
  operation: string;
  group_by: string[];
  time_grain: string | null;
  filters: Filter[];
  aggregations: Aggregation[];
  target_columns: string[];
  sort: Sort[];
  limit: number | null;
  histogram_bins: number | null;
  comparison_period: PeriodComparison | null;
  chart_hint: string;
  description: string | null;
}

export interface PlannerResult {
  outcome: "plan" | "clarify" | "abstain";
  plan: AnalysisPlan | null;
  question: string | null;
  reason: string | null;
  matched_columns: string[];
  clarify_options?: { label: string; column_id: string; kind: string }[];
}

export interface DemoDataset {
  slug: string;
  filename: string;
  title: string;
  domain: string;
  workflow?: "analyst" | "ml";
  description: string;
  starter_question: string;
  suggested_target: string;
}

export interface ColumnProfileBin {
  label: string;
  count: number;
}

export interface ColumnProfile {
  dataset_version: string;
  column_id: string;
  column_name: string;
  dtype: string;
  role: string;
  pii_type: string | null;
  total_rows: number;
  null_count: number;
  distinct_count: number | null;
  kind: "histogram" | "categorical" | "redacted";
  bins: ColumnProfileBin[];
  stats: Record<string, number | null>;
}

export interface SystemStatus {
  datasets: number;
  versions: number;
  models: number;
  dashboards: number;
  jobs: {
    total: number;
    queued: number;
    running: number;
    succeeded: number;
    failed: number;
    cancelled: number;
  };
  latency_ms: {
    samples: number;
    p50: number | null;
    p95: number | null;
  };
  storage_bytes: number;
  pii_redacted_columns: number;
  privacy_mode: string;
  budgets: Record<string, number | string>;
}

export interface PlanContextPreview {
  dataset_version: string;
  dataset_hash: string;
  rows: number;
  privacy_mode: string;
  redacted_columns: string[];
  raw_rows_shared: number;
  columns: {
    id: string;
    name: string;
    dtype: string;
    role: string;
    pii_type: string | null;
    sample_values: unknown[];
  }[];
}

export interface ChartSpec {
  type: "bar" | "line" | "scatter" | "histogram" | "box" | "table";
  x: string | null;
  y: string[];
  series: string | null;
  title: string;
  rationale: string;
}

export interface AnalysisRun {
  replay_of?: string | null;
  id: string;
  job_id: string;
  dataset_version: string;
  plan: AnalysisPlan | null;
  plan_hash: string;
  source_question: string | null;
  sql: string | null;
  chart: ChartSpec | null;
  explanation: string | null;
  warnings: string[];
  created_at: string;
}

export interface ResultArtifact {
  id: string;
  analysis_id: string;
  dataset_version: string;
  dataset_hash: string;
  plan_hash: string;
  sql: string;
  columns: string[];
  dtypes: Record<string, string>;
  rows: unknown[][];
  units: Record<string, string>;
  row_count: number;
  truncated: boolean;
  filters_applied: string[];
  warnings: string[];
  created_at: string;
}

export interface Evidence {
  dataset_version: string;
  dataset_hash: string;
  plan_hash: string;
  sql: string;
  row_count: number;
  truncated: boolean;
  filters_applied: string[];
  units: Record<string, string>;
  warnings: string[];
}

export interface SavedAnalysis {
  id: string;
  title: string;
  dataset_id: string;
  dataset_name: string;
  version: number;
  version_id: string;
  created_at: string;
  replay_of: string | null;
}

export interface SchemaChange { column: string; before: string | null; after: string | null }
export interface ReplayPreview {
  valid: boolean;
  issues: { severity: string; message: string }[];
  schema_changes: SchemaChange[];
}
export interface ReplayEvidence {
  analysis_id: string;
  version: number;
  dataset_version: string;
  dataset_hash: string;
  plan_hash: string;
  input_rows: number;
  result_rows: number;
  truncated: boolean;
}
export type RowStatus = "added" | "removed" | "changed" | "unchanged";
export interface Comparison {
  metric?: MetricDefinition | null;
  counts: Record<RowStatus, number>;
  before: ReplayEvidence;
  after: ReplayEvidence;
  schema_changes: SchemaChange[];
  operation: string;
  total: number;
  rows: {
    key: Record<string, string | null>;
    status: RowStatus;
    before_position: number | null;
    after_position: number | null;
    cells: { column: string; before: string | null; after: string | null; delta: string | null;
             percent: string | null; unit: string | null }[];
  }[];
}

export interface AnalysisBundle {
  analysis: AnalysisRun;
  result: ResultArtifact | null;
  evidence: Evidence | null;
}

export interface JobInfo {
  id: string;
  kind?: string;
  state: string;
  stage?: string | null;
  progress?: number;
  error: string | null;
  analysis_id: string | null;
  train_run_id?: string | null;
  created_at?: string;
  started_at?: string | null;
  finished_at?: string | null;
}

export interface JobPayload {
  job: JobInfo;
  result: ResultArtifact | null;
  analysis: AnalysisRun | null;
}

export interface SubmitRequest {
  dataset_version?: string;
  dataset?: string;
  question?: string;
  plan?: AnalysisPlan;
  owner?: string;
}

export interface SubmitResponse {
  outcome: "job" | "plan" | "clarify" | "abstain";
  job_id?: string;
  analysis_id?: string;
  state?: string;
  question?: string | null;
  reason?: string | null;
  clarify_options?: { label: string; column_id: string; kind: string }[];
}

export interface Health {
  status: string;
  datasets: number;
  settings: Record<string, unknown>;
}

/* ML Studio ------------------------------------------------------------- */

export type TrainTask = "classification" | "regression";
export type SplitStrategy = "random" | "stratified" | "group" | "time";

export interface SplitSpec {
  strategy: SplitStrategy;
  test_size: number;
  seed: number;
  group_column: string | null;
  time_column: string | null;
}

export interface TrainPlan {
  dataset_version: string;
  task: TrainTask;
  target_column: string;
  feature_columns: string[];
  exclude_columns: string[];
  split: SplitSpec;
  candidates: string[];
  primary_metric: string | null;
  cv_folds: number;
  random_state: number;
  max_features: number | null;
  subgroup_column?: string | null;
  description: string | null;
}

export interface TrainPlanProposal {
  outcome: "plan" | "clarify" | "abstain";
  plan: TrainPlan | null;
  question: string | null;
  reason: string | null;
  target_column: string | null;
  auto_decisions: string[];
  withheld: string[];
  preprocessing_summary?: string[];
  leakage_warnings?: string[];
}

export interface CandidateResult {
  name: string;
  label: string;
  complexity: number;
  params: Record<string, unknown>;
  cv_mean: number | null;
  cv_std: number | null;
  fit_seconds: number | null;
  selected: boolean;
  notes: string[];
}

export interface SplitManifest {
  strategy: SplitStrategy;
  train_rows: number;
  test_rows: number;
  dropped_rows: number;
  train_hash: string;
  test_hash: string;
  group_column: string | null;
  time_column: string | null;
  duplicate_overlap: number;
  ordered_by_time: boolean;
}

export interface ConfusionMatrix {
  labels: string[];
  matrix: number[][];
}

export interface FeatureImportance {
  column: string;
  name: string;
  importance: number;
}

export interface CurveData {
  x: number[];
  y: number[];
  auc: number | null;
}

export interface ResidualPoint {
  actual: number;
  predicted: number;
  residual: number;
}

export interface SubgroupMetric {
  group: string;
  n: number;
  metric_value: number | null;
  note: string | null;
}

export interface MLCatalogTask {
  candidates: { key: string; label: string; complexity: number }[];
  metrics: { key: string; label: string; higher_is_better: boolean }[];
  default_metric: string;
  default_candidates: string[];
}

export interface MLCatalog {
  classification: MLCatalogTask;
  regression: MLCatalogTask;
}

export interface CalibrationCurve {
  x: number[];
  y: number[];
  counts: number[];
  ece: number | null;
}

export interface TrainRun {
  id: string;
  job_id: string;
  dataset_version: string;
  dataset_hash: string;
  plan: TrainPlan | null;
  plan_hash: string;
  task: TrainTask;
  primary_metric: string;
  higher_is_better: boolean;
  target_column: string;
  target_name: string;
  feature_columns: string[];
  feature_names: string[];
  split: SplitManifest | null;
  leaderboard: CandidateResult[];
  selected: string | null;
  test_metrics: Record<string, number | null>;
  baseline_metrics: Record<string, number | null>;
  confusion: ConfusionMatrix | null;
  importances: FeatureImportance[];
  roc_curve?: CurveData | null;
  pr_curve?: CurveData | null;
  calibration?: CalibrationCurve | null;
  residual_plot?: ResidualPoint[];
  cv_test_gap?: number | null;
  subgroup_column?: string | null;
  subgroup_metrics?: SubgroupMetric[];
  classes: string[];
  warnings: string[];
  explanation: string | null;
  library_versions: Record<string, string>;
  created_at: string;
}

export interface ModelEvaluateResponse {
  model_id: string;
  dataset_version: string;
  dataset_hash: string;
  task: TrainTask;
  target_name: string;
  rows_evaluated: number;
  dropped_rows: number;
  metrics: Record<string, number | null>;
  registry_metrics: Record<string, number | null>;
  deltas: Record<string, number | null>;
  confusion: ConfusionMatrix | null;
  roc_curve: CurveData | null;
  pr_curve: CurveData | null;
  calibration: CalibrationCurve | null;
  residual_plot: ResidualPoint[];
  warnings: string[];
}

export interface ModelVersion {
  id: string;
  train_run_id: string;
  dataset_version: string;
  dataset_hash: string;
  plan_hash: string;
  task: TrainTask;
  target_column: string;
  target_name: string;
  feature_columns: string[];
  feature_names: string[];
  pipeline_path: string;
  model_file: string;
  input_schema: Record<string, string>;
  metrics: Record<string, number | null>;
  classes: string[];
  model_card: Record<string, unknown>;
  created_at: string;
}

export interface TrainEvidence {
  dataset_version: string;
  dataset_hash: string;
  plan_hash: string;
  selected: string | null;
  primary_metric: string;
  test_metrics: Record<string, number | null>;
  baseline_metrics: Record<string, number | null>;
  cv_test_gap?: number | null;
  calibration_ece?: number | null;
  split: SplitManifest | null;
  warnings: string[];
  library_versions: Record<string, string>;
}

export interface TrainingBundle {
  run: TrainRun;
  model: ModelVersion | null;
  evidence: TrainEvidence | null;
}

export interface TrainSubmitRequest {
  dataset_version: string;
  plan?: TrainPlan | null;
  target?: string;
  task?: string | null;
  primary_metric?: string | null;
  candidates?: string[];
  split_strategy?: string | null;
  group_column?: string | null;
  time_column?: string | null;
  cv_folds?: number;
  test_size?: number | null;
  subgroup_column?: string | null;
  feature_columns?: string[];
  exclude_columns?: string[];
  owner?: string;
}

export interface TrainSubmitResponse {
  outcome: "job" | "plan" | "clarify" | "abstain";
  job_id?: string;
  train_run_id?: string;
  state?: string;
  question?: string | null;
  reason?: string | null;
}

export interface PredictResponse {
  model_id: string;
  task: TrainTask;
  target: string;
  predictions: unknown[];
  probabilities?: Record<string, number>[];
}

/* Insights -------------------------------------------------------------- */

export type InsightKind =
  | "period_change"
  | "outlier_group"
  | "distribution"
  | "correlation";
export type EvidenceClass = "descriptive" | "hypothesis";

export interface InsightScanPlan {
  dataset_version: string;
  kinds: InsightKind[];
  temporal_column: string | null;
  measure_columns: string[];
  dimension_columns: string[];
  filters: Filter[];
  min_group_size: number | null;
  alpha: number | null;
  max_insights: number | null;
  max_dimensions: number | null;
  max_groups: number | null;
  description: string | null;
}

export interface InsightScanProposal {
  outcome: "plan" | "clarify" | "abstain";
  plan: InsightScanPlan | null;
  question: string | null;
  reason: string | null;
  temporal_column: string | null;
  auto_decisions: string[];
  withheld: string[];
}

export interface Insight {
  id: string;
  kind: InsightKind;
  evidence_class: EvidenceClass;
  title: string;
  statement: string;
  measure: string | null;
  measure_name: string | null;
  dimension: string | null;
  dimension_name: string | null;
  group_value: string | null;
  columns: string[];
  n_a: number | null;
  n_b: number | null;
  value_a: number | null;
  value_b: number | null;
  delta: number | null;
  pct_change: number | null;
  effect_size: number | null;
  effect_label: string | null;
  p_value: number | null;
  q_value: number | null;
  score: number;
  effect_score: number;
  evidence_score: number;
  novelty_score: number;
  relevance_score: number;
  metrics: Record<string, number | null>;
  caveats: string[];
}

export interface ScanManifest {
  kinds: InsightKind[];
  measures: string[];
  dimensions: string[];
  temporal_column: string | null;
  periods: string[];
  candidates_tested: number;
  tests_corrected: number;
  significant_before: number;
  reported: number;
  alpha: number;
  min_group_size: number;
  cutoff_q: number | null;
  withheld: string[];
  warnings: string[];
}

export interface InsightRun {
  id: string;
  job_id: string;
  dataset_version: string;
  dataset_hash: string;
  plan: InsightScanPlan | null;
  plan_hash: string;
  kinds: InsightKind[];
  insights: Insight[];
  manifest: ScanManifest | null;
  queries: string[];
  warnings: string[];
  explanation: string | null;
  library_versions: Record<string, string>;
  created_at: string;
}

export interface ScanEvidence {
  dataset_version: string;
  dataset_hash: string;
  plan_hash: string;
  manifest: ScanManifest | null;
  queries: string[];
  warnings: string[];
  library_versions: Record<string, string>;
}

export interface ScanBundle {
  run: InsightRun;
  evidence: ScanEvidence | null;
}

export interface ScanSubmitRequest {
  dataset_version: string;
  plan?: InsightScanPlan | null;
  kinds?: InsightKind[];
  temporal_column?: string | null;
  measure_columns?: string[];
  dimension_columns?: string[];
  min_group_size?: number | null;
  alpha?: number | null;
  max_insights?: number | null;
  max_dimensions?: number | null;
  max_groups?: number | null;
  description?: string | null;
  owner?: string;
}

export interface ScanSubmitResponse {
  outcome: "job" | "plan" | "clarify" | "abstain";
  job_id?: string;
  insight_run_id?: string;
  state?: string;
  question?: string | null;
  reason?: string | null;
}

/* Forecasting ----------------------------------------------------------- */

export type ForecastModel =
  | "naive"
  | "mean"
  | "drift"
  | "linear_trend"
  | "seasonal_naive";
export type SeriesAgg = "sum" | "mean" | "median" | "min" | "max" | "count";

export interface ForecastPlan {
  dataset_version: string;
  temporal_column: string;
  measure_column: string;
  aggregation: SeriesAgg;
  time_grain: string;
  filters: Filter[];
  horizon: number | null;
  season_length: number | null;
  backtest_folds: number | null;
  interval_level: number | null;
  candidates: ForecastModel[];
  description: string | null;
}

export interface ForecastProposal {
  outcome: "plan" | "clarify" | "abstain";
  plan: ForecastPlan | null;
  question: string | null;
  reason: string | null;
  temporal_column: string | null;
  measure_column: string | null;
  auto_decisions: string[];
  withheld: string[];
}

export interface SeriesPoint {
  period: string;
  value: number;
}

export interface ModelScore {
  model: ForecastModel;
  label: string;
  mae: number | null;
  rmse: number | null;
  mape: number | null;
  mase?: number | null;
  directional_accuracy?: number | null;
  folds: number;
  selected: boolean;
}

export interface BacktestFold {
  fold: number;
  train_size: number;
  test_size: number;
  train_start: string | null;
  train_end: string | null;
  test_start: string | null;
  test_end: string | null;
  mae: Record<string, number | null>;
}

export interface ForecastPoint {
  step: number;
  period: string | null;
  forecast: number;
  lower: number | null;
  upper: number | null;
}

export interface ForecastManifest {
  temporal_column: string;
  measure_column: string;
  aggregation: SeriesAgg;
  time_grain: string;
  series_length: number;
  series_start: string | null;
  series_end: string | null;
  horizon: number;
  season_length: number | null;
  backtest_folds: number;
  interval_level: number;
  candidates: ForecastModel[];
  dropped_candidates: string[];
  selected: ForecastModel | null;
  baseline: ForecastModel;
  baseline_mae: number | null;
  selected_mae: number | null;
  baseline_rmse?: number | null;
  selected_rmse?: number | null;
  baseline_mape?: number | null;
  selected_mape?: number | null;
  improvement_pct: number | null;
  residual_std: number | null;
  residual_count: number;
  interval_coverage?: number | null;
  assumptions: string[];
  withheld: string[];
  warnings: string[];
}

export interface ForecastRun {
  id: string;
  job_id: string;
  dataset_version: string;
  dataset_hash: string;
  plan: ForecastPlan | null;
  plan_hash: string;
  temporal_name: string | null;
  measure_name: string | null;
  history: SeriesPoint[];
  forecast: ForecastPoint[];
  backtest: BacktestFold[];
  leaderboard: ModelScore[];
  manifest: ForecastManifest | null;
  queries: string[];
  warnings: string[];
  explanation: string | null;
  library_versions: Record<string, string>;
  created_at: string;
}

export interface ForecastEvidence {
  dataset_version: string;
  dataset_hash: string;
  plan_hash: string;
  manifest: ForecastManifest | null;
  leaderboard: ModelScore[];
  backtest: BacktestFold[];
  queries: string[];
  warnings: string[];
  library_versions: Record<string, string>;
}

export interface ForecastBundle {
  run: ForecastRun;
  evidence: ForecastEvidence | null;
}

export interface ForecastPreviewRequest {
  dataset_version: string;
  temporal_column?: string | null;
  measure_column?: string | null;
  aggregation?: string | null;
  time_grain?: string | null;
  horizon?: number | null;
  season_length?: number | null;
  backtest_folds?: number | null;
  interval_level?: number | null;
  candidates?: ForecastModel[] | null;
  description?: string | null;
}

export interface ForecastSubmitRequest extends ForecastPreviewRequest {
  plan?: ForecastPlan | null;
  owner?: string;
}

export interface ForecastSubmitResponse {
  outcome: "job" | "plan" | "clarify" | "abstain";
  job_id?: string;
  forecast_run_id?: string;
  state?: string;
  question?: string | null;
  reason?: string | null;
}

/* Anomaly detection ----------------------------------------------------- */

export type AnomalyMethod = "iqr" | "mad" | "zscore";

export interface AnomalyPlan {
  dataset_version: string;
  column: string;
  method: AnomalyMethod;
  threshold: number | null;
  group_by: string[];
  filters: Filter[];
  limit: number | null;
  description: string | null;
}

export interface AnomalyProposal {
  outcome: "plan" | "clarify" | "abstain";
  plan: AnomalyPlan | null;
  question: string | null;
  reason: string | null;
  column: string | null;
  auto_decisions: string[];
  withheld: string[];
}

export interface AnomalyGroupStat {
  group: string | null;
  count: number;
  center: number;
  spread: number;
  lower: number;
  upper: number;
  flagged: number;
}

export interface AnomalyPoint {
  group: string | null;
  value: number;
  score: number;
  direction: "high" | "low";
}

export interface AnomalyManifest {
  column: string;
  column_name: string;
  method: string;
  threshold: number;
  group_column: string | null;
  rows_scanned: number;
  groups_analyzed: number;
  anomalies_found: number;
  anomalies_reported: number;
  assumptions: string[];
  warnings: string[];
}

export interface AnomalyRun {
  id: string;
  job_id: string;
  dataset_version: string;
  dataset_hash: string;
  plan: AnomalyPlan | null;
  plan_hash: string;
  column_name: string | null;
  method: string | null;
  threshold: number | null;
  rows_scanned: number;
  groups: AnomalyGroupStat[];
  anomalies: AnomalyPoint[];
  manifest: AnomalyManifest | null;
  queries: string[];
  warnings: string[];
  explanation: string | null;
  library_versions: Record<string, string>;
  created_at: string;
}

export interface AnomalyEvidence {
  dataset_version: string;
  dataset_hash: string;
  plan_hash: string;
  manifest: AnomalyManifest | null;
  queries: string[];
  warnings: string[];
  library_versions: Record<string, string>;
}

export interface AnomalyBundle {
  run: AnomalyRun;
  evidence: AnomalyEvidence | null;
}

export interface AnomalyPreviewRequest {
  dataset_version: string;
  column?: string | null;
  method?: string | null;
  threshold?: number | null;
  group_by?: string[] | null;
  limit?: number | null;
  description?: string | null;
}

export interface AnomalySubmitRequest extends AnomalyPreviewRequest {
  plan?: AnomalyPlan | null;
  owner?: string;
}

export interface AnomalySubmitResponse {
  outcome: "job" | "plan" | "clarify" | "abstain";
  job_id?: string;
  anomaly_run_id?: string;
  state?: string;
  question?: string | null;
  reason?: string | null;
}

/* Clustering ------------------------------------------------------------ */

export interface ClusterPlan {
  dataset_version: string;
  features: string[];
  n_clusters: number | null;
  filters: Filter[];
  description: string | null;
}

export interface ClusterProposal {
  outcome: "plan" | "clarify" | "abstain";
  plan: ClusterPlan | null;
  question: string | null;
  reason: string | null;
  features: string[];
  auto_decisions: string[];
  withheld: string[];
}

export interface ClusterSummary {
  cluster: number;
  size: number;
  share: number;
  centroids: Record<string, number>;
}

export interface KScore {
  k: number;
  silhouette: number | null;
  inertia: number;
}

export interface ClusterManifest {
  features: string[];
  feature_names: string[];
  k: number;
  k_selected_by: string;
  silhouette: number | null;
  inertia: number;
  rows_used: number;
  rows_dropped: number;
  assumptions: string[];
  warnings: string[];
}

export interface ClusterRun {
  id: string;
  job_id: string;
  dataset_version: string;
  dataset_hash: string;
  plan: ClusterPlan | null;
  plan_hash: string;
  features: string[];
  feature_names: string[];
  k: number;
  clusters: ClusterSummary[];
  k_candidates: KScore[];
  silhouette: number | null;
  inertia: number;
  manifest: ClusterManifest | null;
  queries: string[];
  warnings: string[];
  explanation: string | null;
  library_versions: Record<string, string>;
  created_at: string;
}

export interface ClusterEvidence {
  dataset_version: string;
  dataset_hash: string;
  plan_hash: string;
  manifest: ClusterManifest | null;
  k_candidates: KScore[];
  queries: string[];
  warnings: string[];
  library_versions: Record<string, string>;
}

export interface ClusterBundle {
  run: ClusterRun;
  evidence: ClusterEvidence | null;
}

export interface ClusterPreviewRequest {
  dataset_version: string;
  features?: string[] | null;
  n_clusters?: number | null;
  description?: string | null;
}

export interface ClusterSubmitRequest extends ClusterPreviewRequest {
  plan?: ClusterPlan | null;
  owner?: string;
}

export interface ClusterSubmitResponse {
  outcome: "job" | "plan" | "clarify" | "abstain";
  job_id?: string;
  cluster_run_id?: string;
  state?: string;
  question?: string | null;
  reason?: string | null;
}

/* What-if scenarios ----------------------------------------------------- */

export type AdjustmentMode = "pct" | "absolute";
export type ScenarioAgg = "sum" | "mean" | "median" | "min" | "max" | "count";

export interface ScenarioAdjustment {
  column: string;
  mode: AdjustmentMode;
  value: number;
}

export interface ScenarioPlan {
  dataset_version: string;
  measure_column: string;
  aggregation: ScenarioAgg;
  group_by: string[];
  filters: Filter[];
  adjustment: ScenarioAdjustment | null;
  limit: number | null;
  description: string | null;
}

export interface ScenarioProposal {
  outcome: "plan" | "clarify" | "abstain";
  plan: ScenarioPlan | null;
  question: string | null;
  reason: string | null;
  measure_column: string | null;
  auto_decisions: string[];
  withheld: string[];
}

export interface ScenarioRow {
  group: unknown[];
  base: number;
  scenario: number;
  delta: number;
  delta_pct: number | null;
}

export interface ScenarioManifest {
  measure_column: string;
  measure_name: string;
  aggregation: string;
  group_columns: string[];
  group_names: string[];
  adjustment_column: string;
  adjustment_name: string;
  adjustment_mode: string;
  adjustment_value: number;
  groups: number;
  rows_scanned: number;
  assumptions: string[];
  warnings: string[];
}

export interface ScenarioRun {
  id: string;
  job_id: string;
  dataset_version: string;
  dataset_hash: string;
  plan: ScenarioPlan | null;
  plan_hash: string;
  measure_name: string | null;
  group_columns: string[];
  group_names: string[];
  rows: ScenarioRow[];
  manifest: ScenarioManifest | null;
  queries: string[];
  warnings: string[];
  explanation: string | null;
  library_versions: Record<string, string>;
  created_at: string;
}

export interface ScenarioEvidence {
  dataset_version: string;
  dataset_hash: string;
  plan_hash: string;
  manifest: ScenarioManifest | null;
  queries: string[];
  warnings: string[];
  library_versions: Record<string, string>;
}

export interface ScenarioBundle {
  run: ScenarioRun;
  evidence: ScenarioEvidence | null;
}

export interface ScenarioPreviewRequest {
  dataset_version: string;
  measure_column?: string | null;
  aggregation?: string | null;
  group_by?: string[] | null;
  adjustment?: ScenarioAdjustment | null;
  limit?: number | null;
  description?: string | null;
}

export interface ScenarioSubmitRequest extends ScenarioPreviewRequest {
  plan?: ScenarioPlan | null;
  owner?: string;
}

export interface ScenarioSubmitResponse {
  outcome: "job" | "plan" | "clarify" | "abstain";
  job_id?: string;
  scenario_run_id?: string;
  state?: string;
  question?: string | null;
  reason?: string | null;
}

/* Multi-table joins ----------------------------------------------------- */

export type JoinHow = "inner" | "left";
export type JoinAgg = "sum" | "mean" | "median" | "min" | "max" | "count";

export interface JoinPlan {
  left_version: string;
  right_version: string;
  left_key: string;
  right_key: string;
  how: JoinHow;
  group_by: string[];
  measure: string | null;
  aggregation: JoinAgg;
  preview_limit: number | null;
  description: string | null;
}

export interface JoinProposal {
  outcome: "plan" | "clarify" | "abstain";
  plan: JoinPlan | null;
  question: string | null;
  reason: string | null;
  auto_decisions: string[];
  withheld: string[];
}

export interface JoinManifest {
  left_version: string;
  right_version: string;
  left_key: string;
  right_key: string;
  how: JoinHow;
  mode: "aggregate" | "preview";
  left_rows: number;
  right_rows: number;
  left_key_distinct: number;
  right_key_distinct: number;
  joined_rows: number;
  cardinality: string;
  column_count: number;
  assumptions: string[];
  warnings: string[];
}

export interface JoinRun {
  id: string;
  job_id: string;
  dataset_version: string;
  dataset_hash: string;
  left_version: string;
  right_version: string;
  plan: JoinPlan | null;
  plan_hash: string;
  mode: string;
  columns: string[];
  rows: unknown[][];
  row_count: number;
  manifest: JoinManifest | null;
  queries: string[];
  warnings: string[];
  explanation: string | null;
  library_versions: Record<string, string>;
  created_at: string;
}

export interface JoinEvidence {
  dataset_version: string;
  dataset_hash: string;
  left_version: string;
  right_version: string;
  plan_hash: string;
  manifest: JoinManifest | null;
  queries: string[];
  warnings: string[];
  library_versions: Record<string, string>;
}

export interface JoinBundle {
  run: JoinRun;
  evidence: JoinEvidence | null;
}

export interface JoinPreviewRequest {
  left_version: string;
  right_version: string;
  left_key?: string | null;
  right_key?: string | null;
  how?: string | null;
  group_by?: string[] | null;
  measure?: string | null;
  aggregation?: string | null;
  preview_limit?: number | null;
  description?: string | null;
}

export interface JoinSubmitRequest extends JoinPreviewRequest {
  plan?: JoinPlan | null;
  owner?: string;
}

export interface JoinSubmitResponse {
  outcome: "job" | "plan" | "clarify" | "abstain";
  job_id?: string;
  join_run_id?: string;
  state?: string;
  question?: string | null;
  reason?: string | null;
}

/* Saved dashboards ------------------------------------------------------ */

export interface DashboardItem {
  id: string;
  analysis_id: string;
  dataset_version: string;
  title: string;
  chart: ChartSpec;
  note: string | null;
  added_at: string;
  edited: boolean;
}

export interface Dashboard {
  id: string;
  name: string;
  description: string | null;
  owner: string;
  items: DashboardItem[];
  created_at: string;
  updated_at: string;
}

export interface DashboardChartEntry {
  item: DashboardItem;
  analysis: AnalysisRun | null;
  result: ResultArtifact | null;
}

export interface DashboardBundle {
  dashboard: Dashboard;
  charts: DashboardChartEntry[];
}

export interface DashboardCreateRequest {
  name: string;
  description?: string | null;
  owner?: string;
}

export interface DashboardUpdateRequest {
  name?: string | null;
  description?: string | null;
}

export interface DashboardItemRequest {
  analysis_id: string;
  title?: string | null;
  note?: string | null;
  chart?: ChartSpec | null;
}

export interface DashboardItemEditRequest {
  chart?: ChartSpec | null;
  title?: string | null;
  note?: string | null;
}

/* Expert mode ----------------------------------------------------------- */

export interface ValidationIssue {
  severity: string;
  code: string;
  message: string;
  location: string | null;
}

export interface PlanValidationResponse {
  dataset_version: string;
  valid: boolean;
  issues: ValidationIssue[];
}
