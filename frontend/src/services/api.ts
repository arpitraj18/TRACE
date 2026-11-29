// Typed API client. Pages call these functions; they never build URLs themselves.
import type {
  Anomaly, ActivityEvent, ChatMessage, ChatResponse, DashboardSummary, EvaluationResults, FaultType,
  IncidentDetail, IncidentListItem, IncidentStatus, InvestigationReport, JobOut, LogRecord, Page,
  RootCauseResponse, Runbook, RunbookDetail, SearchResponse, ServiceDetail, ServiceHealth, SimulationRequest,
  SimulationRun, Span, SystemMetrics, SystemStatus, TelemetryRecord,
} from "../types/api";

const BASE = import.meta.env.VITE_API_BASE ?? "";

export class ApiError extends Error {
  constructor(public status: number, message: string) {
    super(message);
  }
}

type Params = Record<string, string | number | boolean | null | undefined>;

function qs(params?: Params): string {
  if (!params) return "";
  const s = new URLSearchParams();
  for (const [k, v] of Object.entries(params)) if (v !== undefined && v !== null && v !== "") s.set(k, String(v));
  const str = s.toString();
  return str ? `?${str}` : "";
}

async function request<T>(method: string, path: string, body?: unknown, params?: Params): Promise<T> {
  let res: Response;
  try {
    res = await fetch(`${BASE}${path}${qs(params)}`, {
      method,
      headers: body ? { "Content-Type": "application/json" } : undefined,
      body: body ? JSON.stringify(body) : undefined,
    });
  } catch {
    throw new ApiError(0, "Cannot reach the TRACE API. Is the backend running on port 8000?");
  }
  if (!res.ok) {
    let detail = `${res.status} ${res.statusText}`;
    try {
      const data = await res.json();
      detail = data.errors?.length
        ? `${data.detail}: ${data.errors.map((e: { field: string; message: string }) => `${e.field} ${e.message}`).join("; ")}`
        : data.detail ?? detail;
    } catch { /* non-JSON error body */ }
    throw new ApiError(res.status, detail);
  }
  return res.json() as Promise<T>;
}

export const api = {
  status: () => request<SystemStatus>("GET", "/api/system/status"),
  summary: () => request<DashboardSummary>("GET", "/api/dashboard/summary"),
  metrics: (minutes: number, service?: string) =>
    request<SystemMetrics>("GET", "/api/dashboard/metrics", undefined, { minutes, service }),
  serviceHealth: (minutes = 60) => request<ServiceHealth[]>("GET", "/api/dashboard/service-health", undefined, { minutes }),
  activity: (limit = 30) => request<ActivityEvent[]>("GET", "/api/dashboard/activity", undefined, { limit }),

  service: (name: string) => request<ServiceDetail>("GET", `/api/telemetry/services/${name}`),
  telemetry: (p: Params) => request<Page<TelemetryRecord>>("GET", "/api/telemetry", undefined, p),
  logs: (p: Params) => request<Page<LogRecord>>("GET", "/api/telemetry/logs", undefined, p),
  traces: (p: Params) => request<Page<Span>>("GET", "/api/telemetry/traces", undefined, p),
  anomalies: (p: Params) => request<Page<Anomaly>>("GET", "/api/anomalies", undefined, p),

  incidents: (p: Params) => request<Page<IncidentListItem>>("GET", "/api/incidents", undefined, p),
  incident: (id: number) => request<IncidentDetail>("GET", `/api/incidents/${id}`),
  setIncidentStatus: (id: number, status: IncidentStatus) =>
    request<IncidentDetail>("PATCH", `/api/incidents/${id}`, { status }),
  rootCause: (id: number) => request<RootCauseResponse>("GET", `/api/incidents/${id}/root-cause`),
  analyze: (id: number) => request<RootCauseResponse>("POST", `/api/incidents/${id}/analyze`),
  investigate: (id: number) => request<InvestigationReport>("POST", `/api/incidents/${id}/investigate`),
  chatHistory: (id: number) => request<ChatMessage[]>("GET", `/api/incidents/${id}/chat`),
  chat: (id: number, message: string) => request<ChatResponse>("POST", `/api/incidents/${id}/chat`, { message }),

  simulate: (body: SimulationRequest) => request<JobOut>("POST", "/api/incidents/simulate", body),
  job: (id: string) => request<JobOut>("GET", `/api/jobs/${id}`),
  simulations: (limit = 20) => request<SimulationRun[]>("GET", "/api/simulations", undefined, { limit }),
  faultTypes: () => request<FaultType[]>("GET", "/api/simulations/fault-types"),

  runbooks: () => request<Runbook[]>("GET", "/api/runbooks"),
  runbook: (slug: string) => request<RunbookDetail>("GET", `/api/runbooks/${slug}`),
  reindex: (force = false) => request<Record<string, number>>("POST", "/api/runbooks/reindex", undefined, { force }),
  search: (query: string, k = 6) => request<SearchResponse>("POST", "/api/runbooks/search", { query, k }),

  evaluation: () => request<EvaluationResults>("GET", "/api/evaluation"),
};
