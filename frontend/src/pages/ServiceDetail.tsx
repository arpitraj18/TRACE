import { useState } from "react";
import { Link, useParams } from "react-router-dom";
import { Activity, FileText, GitFork, ScrollText, ShieldAlert } from "lucide-react";
import { api } from "../services/api";
import { useApi } from "../hooks/useApi";
import { Box, Empty, ErrorState, HealthDot, Loading, Tabs } from "../components/ui";
import { Legend, TimeChart } from "../components/Charts";
import { IncidentRow } from "../components/Incident";
import { LogsTable, TracesTable } from "../components/TelemetryTables";
import { fmtNum, fmtTime, METRIC_LABELS } from "../hooks/format";

type Tab = "overview" | "metrics" | "logs" | "traces" | "incidents";
const CHARTS: { key: string; color: string; unit: string }[] = [
  { key: "latency_ms", color: "#d29922", unit: " ms" }, { key: "error_rate", color: "#f85149", unit: "%" },
  { key: "cpu_usage", color: "#3fb950", unit: "%" }, { key: "memory_usage", color: "#a371f7", unit: "%" },
  { key: "db_connections", color: "#2f81f7", unit: "" }, { key: "request_count", color: "#39c5cf", unit: "" },
];

export default function ServiceDetail() {
  const { name = "" } = useParams();
  const [tab, setTab] = useState<Tab>("overview");
  const [minutes, setMinutes] = useState(60);
  const svc = useApi(() => api.service(name), [name], 20000);
  const series = useApi(() => api.telemetry({ service: name, minutes, page_size: 500 }), [name, minutes]);
  const incidents = useApi(() => api.incidents({ service: name, page_size: 20 }), [name]);
  const anomalies = useApi(() => api.anomalies({ service: name, method: "isolation_forest", page_size: 10 }), [name]);
  if (svc.error) return <ErrorState message={svc.error} onRetry={svc.reload} />;
  const s = svc.data;
  const ref = s?.last_sample ? new Date(s.last_sample).getTime() : Date.now();
  const points = series.data?.items ?? [];
  return (
    <div className="stack">
      <div className="page-head">
        <div>
          <h1 className="page-title row"><span className="mono">{name}</span>{s && <HealthDot status={s.status} />}</h1>
          <p className="page-sub">{s?.display_name}: {s?.description}</p>
        </div>
        <div className="btn-group" role="group" aria-label="Time range">
          {[30, 60, 180].map((m) => <button key={m} className={`btn btn-sm ${minutes === m ? "selected" : ""}`} onClick={() => setMinutes(m)}>{m < 60 ? `${m}m` : `${m / 60}h`}</button>)}
        </div>
      </div>
      <Tabs<Tab> value={tab} onChange={setTab} tabs={[
        { key: "overview", label: "Overview", icon: <FileText size={14} /> },
        { key: "metrics", label: "Metrics", icon: <Activity size={14} /> },
        { key: "logs", label: "Logs", icon: <ScrollText size={14} /> },
        { key: "traces", label: "Traces", icon: <GitFork size={14} /> },
        { key: "incidents", label: "Incidents", icon: <ShieldAlert size={14} />, count: incidents.data?.total },
      ]} />
      {!s ? <Loading /> : tab === "overview" ? (
        <div className="issue-layout">
          <div className="stack">
            <Box title="Latency and errors" flush>
              <div className="chart-box"><div className="chart-title"><Legend series={[{ key: "l", label: "latency ms", color: "#d29922" }, { key: "e", label: "error %", color: "#f85149" }]} /></div>
                <TimeChart data={points} series={[{ key: "latency_ms", label: "latency", color: "#d29922" }, { key: "error_rate", label: "error %", color: "#f85149" }]} /></div>
            </Box>
            <Box title="Recent Isolation Forest anomalies" flush>
              {anomalies.data?.items.length ? (
                <div className="table-wrap"><table className="table table-dense">
                  <thead><tr><th>Time</th><th className="num">Score</th><th>Top metric</th><th>Value</th><th>Incident</th></tr></thead>
                  <tbody>{anomalies.data.items.map((a) => (
                    <tr key={a.id}><td className="mono">{fmtTime(a.timestamp, true)}</td><td className="num">{a.score.toFixed(3)}</td>
                      <td>{METRIC_LABELS[a.top_metric] ?? a.top_metric}</td><td className="mono">{fmtNum(a.metric_values[a.top_metric], 1)}</td>
                      <td>{a.incident_id ? <Link to={`/incidents/${a.incident_id}`} className="mono">INC-{String(a.incident_id).padStart(4, "0")}</Link> : <span className="subtle">none</span>}</td></tr>))}</tbody>
                </table></div>) : <Empty title="No anomalies recorded" />}
            </Box>
          </div>
          <aside className="issue-side-panel">
            <div className="side-section"><h4>Health</h4><HealthDot status={s.status} text /></div>
            <div className="side-section"><h4>Last hour</h4>
              <dl className="kv" style={{ gridTemplateColumns: "110px 1fr" }}>
                <dt>Error rate</dt><dd className="mono">{fmtNum(s.error_rate, 2)}%</dd>
                <dt>P95 latency</dt><dd className="mono">{fmtNum(s.p95_latency_ms, 0)} ms</dd>
                <dt>CPU</dt><dd className="mono">{fmtNum(s.cpu_usage)}%</dd>
                <dt>Memory</dt><dd className="mono">{fmtNum(s.memory_usage)}%</dd>
                <dt>Requests</dt><dd className="mono">{fmtNum(s.request_rate, 1)}/s</dd>
              </dl></div>
            <div className="side-section"><h4>Calls (dependencies)</h4><div className="tag-list">{s.dependencies.length ? s.dependencies.map((d) => <Link key={d} to={`/services/${d}`} className="label label-mono">{d}</Link>) : <span className="muted">none</span>}</div></div>
            <div className="side-section"><h4>Called by (dependents)</h4><div className="tag-list">{s.dependents.length ? s.dependents.map((d) => <Link key={d} to={`/services/${d}`} className="label label-mono">{d}</Link>) : <span className="muted">none</span>}</div></div>
            <div className="side-section"><h4>Last sample</h4><span className="mono small">{fmtTime(s.last_sample, true)} UTC</span></div>
          </aside>
        </div>
      ) : tab === "metrics" ? (
        series.loading && !series.data ? <Loading /> : (
          <div className="grid-2">
            {CHARTS.map((c) => (
              <Box key={c.key} title={METRIC_LABELS[c.key]} flush>
                <div className="chart-box"><TimeChart data={points} series={[{ key: c.key, label: METRIC_LABELS[c.key], color: c.color }]} unit={c.unit} height={170} /></div>
              </Box>
            ))}
          </div>
        )
      ) : tab === "logs" ? <LogsTable service={name} minutes={minutes} />
        : tab === "traces" ? <TracesTable service={name} minutes={minutes} />
        : (
          <Box flush title="Incidents involving this service">
            {incidents.data?.items.length ? incidents.data.items.map((i) => <IncidentRow key={i.id} inc={i} reference={ref} />)
              : <Empty title="No incidents involve this service" />}
          </Box>
        )}
    </div>
  );
}
