// Mirrors backend/app/schemas/api.py. Keep both files in sync when the API changes.

export type Severity = "critical" | "high" | "medium" | "low";
export type IncidentStatus = "open" | "investigating" | "resolved";
export type HealthStatus = "healthy" | "degraded" | "critical" | "no_data";
export type StatementCategory = "observed" | "ml_prediction" | "hypothesis" | "action";

export interface Page<T> { items: T[]; total: number; page: number; page_size: number }

export interface ServiceHealth {
  name: string; display_name: string; description: string; tier: string; dependencies: string[];
  status: HealthStatus; error_rate: number | null; p95_latency_ms: number | null; cpu_usage: number | null;
  memory_usage: number | null; request_rate: number | null; active_anomalies: number; open_incidents: number;
  last_sample: string | null; last_activity: string | null;
}
export interface ServiceDetail extends ServiceHealth { dependents: string[] }

export interface TelemetryRecord {
  id: number; service: string; timestamp: string; cpu_usage: number; memory_usage: number; latency_ms: number;
  error_rate: number; request_count: number; db_connections: number; source: string;
}
export interface LogRecord {
  id: number; service: string; timestamp: string; severity: string; message: string;
  trace_id: string | null; span_id: string | null;
}
export interface Span {
  id: number; trace_id: string; span_id: string; parent_span_id: string | null; service: string;
  operation: string; start_time: string; duration_ms: number; status_code: string;
}
export interface Anomaly {
  id: number; service: string; timestamp: string; method: string; score: number; threshold: number;
  top_metric: string; metric_values: Record<string, number>; metric_deviations: Record<string, number>;
  incident_id: number | null;
}

export interface IncidentListItem {
  id: number; number: string; title: string; severity: Severity; status: IncidentStatus; start_time: string;
  end_time: string; duration_seconds: number; created_at: string; services: string[];
  leading_candidate: string | null; leading_score: number | null; detection_method: string; simulated: boolean;
}
export interface AffectedService {
  service: string; first_anomaly_at: string; anomaly_count: number; max_score: number; top_metric: string;
}
export interface Prediction {
  service: string; rank: number; score: number; model_name: string; features: Record<string, number>;
  contributions: Record<string, number>; explanation: string; created_at: string;
}
export interface TimelineEvent { timestamp: string; kind: string; title: string; detail: string }
export interface EvidenceLog {
  id: number; timestamp: string; service: string; severity: string; message: string; trace_id: string | null;
  count: number;
}
export interface EvidenceTrace {
  trace_id: string; error_spans: number; start_time: string; services: string[]; failing_services: string[];
}
export interface IncidentEvidence {
  logs: EvidenceLog[]; traces: EvidenceTrace[];
  deployments: { service: string; timestamp: string; version: string; description: string }[];
  dependencies: { caller: string; callee: string }[]; involved_services: string[];
}
export interface GroundTruth {
  simulation_run_id: number; fault_type: string; target_service: string | null; intensity: number;
  fault_start: string | null; fault_end: string | null;
}
export interface ReportStatement { text: string; category: StatementCategory; refs: string[]; downgraded?: boolean }
export interface ReportBody {
  notice?: string; summary: string; what_happened: ReportStatement[];
  leading_candidate: { service: string | null; why_ranked_first: ReportStatement[] };
  supporting_evidence: ReportStatement[]; historical_incidents: ReportStatement[];
  runbook_references: ReportStatement[]; alternative_explanations: ReportStatement[];
  recommended_steps: ReportStatement[]; uncertainties: ReportStatement[];
}
export interface EvidenceItem { id: string; kind: string; source: string; text: string; data: Record<string, unknown> }
export interface ValidationResult {
  passed: boolean; warnings: string[]; checks: { name: string; passed: boolean; detail: string }[];
  cited_evidence: string[]; evidence_count: number;
}
export interface InvestigationReport {
  id: number; incident_id: number; mode: "llm" | "mock"; provider: string; model: string; report: ReportBody;
  evidence: EvidenceItem[]; validation: ValidationResult; workflow_trace: { node: string; ms: number; note: string }[];
  created_at: string;
}
export interface IncidentDetail extends IncidentListItem {
  summary: string; resolved_at: string | null; affected: AffectedService[]; predictions: Prediction[];
  timeline: TimelineEvent[]; evidence: IncidentEvidence; anomaly_count: number; ground_truth: GroundTruth | null;
  latest_report: InvestigationReport | null;
}
export interface RootCauseResponse {
  incident_id: number; model_name: string | null; scores_are_probabilities: boolean; note: string;
  predictions: Prediction[]; feature_descriptions: Record<string, string>;
}

export interface JobOut {
  id: string; kind: string; status: "queued" | "running" | "succeeded" | "failed"; params: Record<string, unknown>;
  steps: { name: string; status: string; started_at: string | null; finished_at: string | null }[];
  logs: { timestamp: string; level: string; message: string }[];
  result: Record<string, any> | null; error: string | null; created_at: string; updated_at: string; backend: string;
}
export interface SimulationRun {
  id: number; fault_type: string; target_service: string | null; intensity: number; window_start: string;
  window_end: string; fault_start: string | null; fault_end: string | null; status: string; job_id: string | null;
  incident_id: number | null; summary: Record<string, any>; ground_truth: Record<string, any>; created_at: string;
}
export interface FaultType { key: string; label: string; description: string; primary_metrics: string[] }
export interface SimulationRequest {
  fault_type: string; service?: string | null; duration_minutes: number; intensity: number;
  baseline_minutes?: number; recovery_minutes?: number; seed?: number | null;
}

export interface EvidenceRef { id: string; kind: string; source: string; text: string; title?: string | null }
export interface ChatMessage {
  id: number; role: "user" | "assistant"; content: string; mode: string; evidence_refs: EvidenceRef[];
  grounded: boolean; created_at: string;
}
export interface ChatResponse { incident_id: number; question: ChatMessage; answer: ChatMessage; mode: "llm" | "mock" }

export interface Runbook {
  id: number; slug: string; title: string; doc_type: string; services: string[]; source_path: string;
  chunk_count: number; embedding_provider: string; updated_at: string;
}
export interface RunbookDetail extends Runbook { content: string }
export interface SearchHit {
  chunk_id: number; ref: string; slug: string; title: string; doc_type: string; heading: string; content: string;
  vector_rank: number | null; keyword_rank: number | null; vector_score: number | null;
  keyword_score: number | null; rrf_score: number;
}
export interface SearchResponse { query: string; embedding_provider: string; embeddings_are_mock: boolean; hits: SearchHit[] }

export interface DashboardSummary {
  overall_health: HealthStatus; services_monitored: number; services_by_status: Record<string, number>;
  active_incidents: number; active_incidents_by_severity: Record<Severity, number>; anomalies_24h: number;
  detection_method: string; data_through: string | null; total_incidents: number;
}
export interface MetricPoint {
  timestamp: string; request_rate: number; error_rate: number; latency_avg_ms: number; latency_max_ms: number;
  cpu_avg: number; memory_avg: number;
}
export interface SystemMetrics {
  start: string; end: string; step_seconds: number; service: string | null; points: MetricPoint[];
  incident_windows: { id: number; start: string; end: string; severity: Severity }[];
}
export interface ActivityEvent { timestamp: string; kind: string; severity: Severity | null; title: string; incident_id: number | null }
export interface SystemStatus {
  app: string; environment: string; version: string; database: { dialect: string; pgvector: string | null };
  redis: { configured: boolean; reachable: boolean | null; error?: string }; job_backend: string;
  detection_method: string; models: Record<string, any>;
  llm: { mode: "llm" | "mock"; provider: string; model: string; reason: string };
  embeddings: { mode: "api" | "mock"; provider: string; dimensions: number };
  knowledge_base: { documents: number; chunks: number }; data_through: string | null;
}

// Evaluation results are produced by ml/evaluate.py; only the fields the UI reads are typed.
export interface RankingMethod { top1: number; top3: number; mrr: number; top1_by_fault_type: Record<string, number> }
export interface DetectionResult {
  label: string; precision: number; recall: number; f1: number; tp: number; fp: number; fn: number;
  scenario_detection_rate: number; median_detection_delay_s: number | null;
  false_alarm_rows_per_hour_normal: number; recall_by_fault_type: Record<string, number | null>;
}
export interface EvaluationResults {
  generated_at: string;
  dataset: Record<string, any>;
  config: Record<string, any>;
  anomaly_detection: Record<string, DetectionResult>;
  correlation: Record<string, Record<string, any>>;
  root_cause: {
    holdout: { incidents: number; candidates_per_incident: number; methods: Record<string, RankingMethod>;
      random_expectation: { top1: number; top3: number; mrr: number };
      xgboost_classification_at_0_5?: { precision: number; recall: number; f1: number };
      subsets?: Record<string, any> };
    cross_validation: { folds: number; summary: Record<string, { mean: number; std: number }> };
    leave_one_fault_type_out: Record<string, Record<string, { top1: number; top3: number; mrr: number }>>;
    stress_test: { incidents: number; methods: Record<string, RankingMethod> };
    feature_importance: Record<string, number>;
    model: Record<string, any>;
  };
  charts: string[];
}
