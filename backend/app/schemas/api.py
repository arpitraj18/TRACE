"""Pydantic schemas: the exact JSON contract between backend and frontend.

frontend/src/types/api.ts mirrors these models field-for-field.
"""
from __future__ import annotations

from datetime import datetime
from typing import Any, Generic, Literal, TypeVar

from pydantic import BaseModel, ConfigDict, Field, field_validator

T = TypeVar("T")

Severity = Literal["critical", "high", "medium", "low"]
IncidentStatus = Literal["open", "investigating", "resolved"]
FaultType = Literal["none", "cpu_spike", "memory_spike", "db_connection_exhaustion", "high_latency",
                    "http_500_spike", "service_crash", "dependency_timeout"]


class ORM(BaseModel):
    model_config = ConfigDict(from_attributes=True)


class Page(BaseModel, Generic[T]):
    items: list[T]
    total: int
    page: int
    page_size: int


# --------------------------------------------------------------------------- telemetry
class MetricIn(BaseModel):
    timestamp: datetime
    service: str
    cpu_usage: float = Field(ge=0, le=100)
    memory_usage: float = Field(ge=0, le=100)
    latency_ms: float = Field(ge=0)
    error_rate: float = Field(ge=0, le=100)
    request_count: float = Field(ge=0)
    db_connections: float = Field(ge=0)


class LogIn(BaseModel):
    timestamp: datetime
    service: str
    severity: Literal["DEBUG", "INFO", "WARN", "ERROR", "CRITICAL"]
    message: str = Field(min_length=1, max_length=4000)
    trace_id: str | None = Field(default=None, max_length=32)
    span_id: str | None = Field(default=None, max_length=16)


class SpanIn(BaseModel):
    trace_id: str = Field(min_length=1, max_length=32)
    span_id: str = Field(min_length=1, max_length=16)
    parent_span_id: str | None = Field(default=None, max_length=16)
    service: str
    operation: str = Field(max_length=128)
    start_time: datetime
    duration_ms: float = Field(ge=0)
    status_code: Literal["OK", "ERROR"] = "OK"


class DeploymentIn(BaseModel):
    timestamp: datetime
    service: str
    version: str = Field(max_length=64)
    description: str = ""


class TelemetryIngestRequest(BaseModel):
    metrics: list[MetricIn] = Field(default_factory=list, max_length=20000)
    logs: list[LogIn] = Field(default_factory=list, max_length=20000)
    spans: list[SpanIn] = Field(default_factory=list, max_length=20000)
    deployments: list[DeploymentIn] = Field(default_factory=list, max_length=1000)


class IngestResponse(BaseModel):
    accepted: dict[str, int]
    detect: dict[str, int] | None = None


class TelemetryRecordOut(ORM):
    id: int
    service: str
    timestamp: datetime
    cpu_usage: float
    memory_usage: float
    latency_ms: float
    error_rate: float
    request_count: float
    db_connections: float
    source: str


class LogOut(ORM):
    id: int
    service: str
    timestamp: datetime
    severity: str
    message: str
    trace_id: str | None
    span_id: str | None


class SpanOut(ORM):
    id: int
    trace_id: str
    span_id: str
    parent_span_id: str | None
    service: str
    operation: str
    start_time: datetime
    duration_ms: float
    status_code: str


class ServiceHealth(BaseModel):
    name: str
    display_name: str
    description: str
    tier: str
    dependencies: list[str]
    status: Literal["healthy", "degraded", "critical", "no_data"]
    error_rate: float | None
    p95_latency_ms: float | None
    cpu_usage: float | None
    memory_usage: float | None
    request_rate: float | None
    active_anomalies: int
    open_incidents: int
    last_sample: datetime | None
    last_activity: datetime | None


class ServiceDetail(ServiceHealth):
    dependents: list[str]


# --------------------------------------------------------------------------- anomalies
class DetectRequest(BaseModel):
    start: datetime | None = None
    end: datetime | None = None
    minutes: int = Field(default=60, ge=1, le=7 * 24 * 60)
    correlate: bool = True


class DetectResponse(BaseModel):
    start: datetime
    end: datetime
    samples_scored: int
    anomalies_created: dict[str, int]
    incidents_created: list[int]


class AnomalyOut(ORM):
    id: int
    service: str
    timestamp: datetime
    method: str
    score: float
    threshold: float
    top_metric: str
    metric_values: dict[str, float]
    metric_deviations: dict[str, float]
    incident_id: int | None


# --------------------------------------------------------------------------- incidents
class IncidentServiceOut(BaseModel):
    service: str
    first_anomaly_at: datetime
    anomaly_count: int
    max_score: float
    top_metric: str


class PredictionOut(BaseModel):
    service: str
    rank: int
    score: float
    model_name: str
    features: dict[str, float]
    contributions: dict[str, float]
    explanation: str
    created_at: datetime


class IncidentListItem(BaseModel):
    id: int
    number: str
    title: str
    severity: Severity
    status: IncidentStatus
    start_time: datetime
    end_time: datetime
    duration_seconds: int
    created_at: datetime
    services: list[str]
    leading_candidate: str | None
    leading_score: float | None
    detection_method: str
    simulated: bool


class TimelineEvent(BaseModel):
    timestamp: datetime
    kind: str
    title: str
    detail: str


class EvidenceLog(BaseModel):
    id: int
    timestamp: datetime
    service: str
    severity: str
    message: str
    trace_id: str | None
    count: int


class EvidenceTrace(BaseModel):
    trace_id: str
    error_spans: int
    start_time: datetime
    services: list[str]
    failing_services: list[str]


class EvidenceDeployment(BaseModel):
    service: str
    timestamp: datetime
    version: str
    description: str


class IncidentEvidence(BaseModel):
    logs: list[EvidenceLog]
    traces: list[EvidenceTrace]
    deployments: list[EvidenceDeployment]
    dependencies: list[dict[str, str]]
    involved_services: list[str]


class GroundTruth(BaseModel):
    simulation_run_id: int
    fault_type: str
    target_service: str | None
    intensity: float
    fault_start: datetime | None
    fault_end: datetime | None


class ReportStatement(BaseModel):
    text: str
    category: str = "hypothesis"
    refs: list[str] = Field(default_factory=list)
    downgraded: bool = False


class InvestigationReportOut(BaseModel):
    id: int
    incident_id: int
    mode: Literal["llm", "mock"]
    provider: str
    model: str
    report: dict[str, Any]
    evidence: list[dict[str, Any]]
    validation: dict[str, Any]
    workflow_trace: list[dict[str, Any]]
    created_at: datetime


class IncidentDetail(IncidentListItem):
    summary: str
    resolved_at: datetime | None
    affected: list[IncidentServiceOut]
    predictions: list[PredictionOut]
    timeline: list[TimelineEvent]
    evidence: IncidentEvidence
    anomaly_count: int
    ground_truth: GroundTruth | None
    latest_report: InvestigationReportOut | None


class IncidentStatusUpdate(BaseModel):
    status: IncidentStatus


class RootCauseResponse(BaseModel):
    incident_id: int
    model_name: str | None
    scores_are_probabilities: bool = False
    note: str
    predictions: list[PredictionOut]
    feature_descriptions: dict[str, str]


# --------------------------------------------------------------------------- simulation / jobs
class SimulationRequest(BaseModel):
    fault_type: FaultType
    service: str | None = None
    duration_minutes: float = Field(default=5, ge=0.5, le=30)
    intensity: float = Field(default=0.8, ge=0.1, le=1.0)
    baseline_minutes: float = Field(default=10, ge=6, le=60)
    recovery_minutes: float = Field(default=3, ge=0, le=30)
    seed: int | None = Field(default=None, ge=0)

    @field_validator("service")
    @classmethod
    def strip(cls, v: str | None) -> str | None:
        return v.strip() if v else v


class JobStep(BaseModel):
    name: str
    status: str
    started_at: str | None
    finished_at: str | None


class JobLog(BaseModel):
    timestamp: str
    level: str
    message: str


class JobOut(BaseModel):
    id: str
    kind: str
    status: Literal["queued", "running", "succeeded", "failed"]
    params: dict[str, Any]
    steps: list[JobStep]
    logs: list[JobLog]
    result: dict[str, Any] | None
    error: str | None
    created_at: str
    updated_at: str
    backend: str


class SimulationRunOut(ORM):
    id: int
    fault_type: str
    target_service: str | None
    intensity: float
    window_start: datetime
    window_end: datetime
    fault_start: datetime | None
    fault_end: datetime | None
    status: str
    job_id: str | None
    incident_id: int | None
    summary: dict[str, Any]
    ground_truth: dict[str, Any]
    created_at: datetime


class FaultTypeOut(BaseModel):
    key: str
    label: str
    description: str
    primary_metrics: list[str]


# --------------------------------------------------------------------------- GenAI
class ChatRequest(BaseModel):
    message: str = Field(min_length=1, max_length=2000)


class MessageOut(ORM):
    id: int
    role: str
    content: str
    mode: str
    evidence_refs: list[dict[str, Any]]
    grounded: bool
    created_at: datetime


class ChatResponse(BaseModel):
    incident_id: int
    question: MessageOut
    answer: MessageOut
    mode: Literal["llm", "mock"]


# --------------------------------------------------------------------------- knowledge
class RunbookOut(BaseModel):
    id: int
    slug: str
    title: str
    doc_type: str
    services: list[str]
    source_path: str
    chunk_count: int
    embedding_provider: str
    updated_at: datetime


class RunbookDetail(RunbookOut):
    content: str


class SearchRequest(BaseModel):
    query: str = Field(min_length=2, max_length=1000)
    k: int = Field(default=6, ge=1, le=20)
    doc_types: list[Literal["runbook", "postmortem", "incident"]] | None = None


class SearchHit(BaseModel):
    chunk_id: int
    ref: str
    slug: str
    title: str
    doc_type: str
    heading: str
    content: str
    vector_rank: int | None
    keyword_rank: int | None
    vector_score: float | None
    keyword_score: float | None
    rrf_score: float


class SearchResponse(BaseModel):
    query: str
    embedding_provider: str
    embeddings_are_mock: bool
    hits: list[SearchHit]


# --------------------------------------------------------------------------- dashboard
class DashboardSummary(BaseModel):
    overall_health: Literal["healthy", "degraded", "critical", "no_data"]
    services_monitored: int
    services_by_status: dict[str, int]
    active_incidents: int
    active_incidents_by_severity: dict[str, int]
    anomalies_24h: int
    detection_method: str
    data_through: datetime | None
    total_incidents: int


class MetricPoint(BaseModel):
    timestamp: datetime
    request_rate: float
    error_rate: float
    latency_avg_ms: float
    latency_max_ms: float
    cpu_avg: float
    memory_avg: float


class SystemMetrics(BaseModel):
    start: datetime
    end: datetime
    step_seconds: int
    service: str | None
    points: list[MetricPoint]
    incident_windows: list[dict[str, Any]]


class ActivityEvent(BaseModel):
    timestamp: datetime
    kind: str
    severity: str | None
    title: str
    incident_id: int | None


class SystemStatus(BaseModel):
    app: str
    environment: str
    version: str
    database: dict[str, Any]
    redis: dict[str, Any]
    job_backend: str
    detection_method: str
    models: dict[str, Any]
    llm: dict[str, Any]
    embeddings: dict[str, Any]
    knowledge_base: dict[str, Any]
    data_through: datetime | None
