// Formatting helpers. All timestamps are displayed in UTC to match logs and traces.
export function fmtTime(iso: string | null | undefined, withDate = false): string {
  if (!iso) return "—";
  const d = new Date(iso);
  const t = d.toISOString();
  return withDate ? `${t.slice(0, 10)} ${t.slice(11, 19)}` : t.slice(11, 19);
}

export function fmtRelative(iso: string | null | undefined, reference = Date.now()): string {
  if (!iso) return "never";
  const diff = (reference - new Date(iso).getTime()) / 1000;
  const future = diff < 0;
  const s = Math.abs(diff);
  const v = s < 60 ? `${Math.round(s)}s` : s < 3600 ? `${Math.round(s / 60)}m` : s < 86400
    ? `${Math.round(s / 3600)}h` : `${Math.round(s / 86400)}d`;
  return future ? `in ${v}` : `${v} ago`;
}

export function fmtDuration(seconds: number): string {
  if (seconds < 60) return `${seconds}s`;
  const m = Math.floor(seconds / 60);
  const s = seconds % 60;
  return s ? `${m}m ${s}s` : `${m}m`;
}

export function fmtNum(v: number | null | undefined, digits = 1): string {
  return v === null || v === undefined ? "—" : v.toFixed(digits);
}

export const pct = (v: number) => `${(v * 100).toFixed(1)}%`;

export const METRIC_LABELS: Record<string, string> = {
  cpu_usage: "CPU", memory_usage: "Memory", latency_ms: "Latency", error_rate: "Error rate",
  request_count: "Requests", db_connections: "DB connections",
};

export const FEATURE_LABELS: Record<string, string> = {
  cpu_dev: "CPU deviation", memory_dev: "Memory deviation", latency_dev: "Latency deviation",
  error_rate_dev: "Error-rate deviation", db_connections_dev: "DB-connection deviation",
  request_drop_dev: "Request drop", anomaly_score: "Anomaly score", anomaly_count: "Anomalous samples",
  time_since_first_anomaly_s: "Time since first anomaly", num_downstream_failures: "Dependent services failing",
  anomalous_dependencies: "Anomalous dependencies", recent_deployment: "Recent deployment",
  error_log_count: "Error log lines",
};
