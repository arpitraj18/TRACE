import { useMemo, useState } from "react";
import { Link } from "react-router-dom";
import { Activity, Bot, FlaskConical, GitBranch, Rocket, ShieldAlert, CheckCircle2 } from "lucide-react";
import { api } from "../services/api";
import { useApi } from "../hooks/useApi";
import { useRefreshSignal } from "../components/Layout";
import { Box, Empty, ErrorState, HealthDot, Loading } from "../components/ui";
import { IncidentRow } from "../components/Incident";
import { Legend, TimeChart } from "../components/Charts";
import { fmtNum, fmtRelative, fmtTime } from "../hooks/format";

const RANGES = [30, 60, 180, 360];
const ACT_ICON = { incident: ShieldAlert, resolved: CheckCircle2, simulation: FlaskConical, deployment: Rocket, investigation: Bot, rca: GitBranch } as const;

export default function Overview() {
  const [minutes, setMinutes] = useState(60);
  const summary = useApi(() => api.summary(), [], 15000);
  const metrics = useApi(() => api.metrics(minutes), [minutes], 15000);
  const health = useApi(() => api.serviceHealth(minutes), [minutes], 15000);
  const activity = useApi(() => api.activity(12), [], 15000);
  const incidents = useApi(() => api.incidents({ status: "open", page_size: 6 }), [], 15000);
  useRefreshSignal(() => { summary.reload(); metrics.reload(); health.reload(); activity.reload(); incidents.reload(); });

  const s = summary.data;
  const ref = s?.data_through ? new Date(s.data_through).getTime() : Date.now();
  const bands = useMemo(() => (metrics.data?.incident_windows ?? []).map((w) => ({ start: w.start, end: w.end })), [metrics.data]);
  const points = metrics.data?.points ?? [];

  if (summary.error) return <ErrorState message={summary.error} onRetry={summary.reload} />;
  const empty = s && !s.data_through;
  return (
    <div className="stack" style={{ gap: 24 }}>
      <div className="page-head">
        <div>
          <h1 className="page-title">System Overview</h1>
          <p className="page-sub">Six simulated services of a checkout platform. Data through <span className="mono">{fmtTime(s?.data_through, true)}</span> UTC.</p>
        </div>
        <div className="btn-group" role="group" aria-label="Time range">
          {RANGES.map((r) => (
            <button key={r} className={`btn btn-sm ${minutes === r ? "selected" : ""}`} onClick={() => setMinutes(r)}>
              {r < 60 ? `${r}m` : `${r / 60}h`}
            </button>
          ))}
        </div>
      </div>

      {empty && (
        <Box><Empty title="No telemetry yet" icon={<FlaskConical size={24} />}>
          <p>Seed demo data with <code>python scripts/seed_database.py --demo</code>, or start a simulation.</p>
          <Link to="/simulator" className="btn btn-primary">Open fault simulator</Link>
        </Empty></Box>
      )}

      <div className="summary-strip">
        <div className="summary-item"><div className="k">Overall health</div>
          <div className="v">{s ? <><HealthDot status={s.overall_health} />{{ healthy: "Healthy", degraded: "Degraded", critical: "Critical", no_data: "No data" }[s.overall_health]}</> : "—"}</div>
          <div className="d">{s ? `${s.services_by_status.healthy ?? 0} healthy, ${(s.services_by_status.degraded ?? 0) + (s.services_by_status.critical ?? 0)} with active anomalies` : ""}</div></div>
        <div className="summary-item"><div className="k">Active incidents</div>
          <div className="v">{s?.active_incidents ?? "—"}</div>
          <div className="d">{s ? `${s.active_incidents_by_severity.critical} critical, ${s.active_incidents_by_severity.high} high` : ""}</div></div>
        <div className="summary-item"><div className="k">Services monitored</div><div className="v">{s?.services_monitored ?? "—"}</div><div className="d">dependency graph of 6 services</div></div>
        <div className="summary-item"><div className="k">Anomalies (24h)</div><div className="v">{s?.anomalies_24h ?? "—"}</div><div className="d">detector: {s?.detection_method.replace("_", " ")}</div></div>
      </div>

      <div className="overview-grid">
        <div className="stack" style={{ gap: 24 }}>
          <Box title="System activity" flush actions={<span className="xs muted">shaded = incident windows</span>}>
            {metrics.loading && !metrics.data ? <Loading /> : metrics.error ? <ErrorState message={metrics.error} /> : (
              <div className="grid-2" style={{ gap: 0 }}>
                {[
                  { t: "Request rate (req/s)", series: [{ key: "request_rate", label: "req/s", color: "#2f81f7" }], unit: "" },
                  { t: "Error rate (%)", series: [{ key: "error_rate", label: "error %", color: "#f85149" }], unit: "%" },
                  { t: "Latency (ms)", series: [{ key: "latency_avg_ms", label: "weighted avg", color: "#d29922" }, { key: "latency_max_ms", label: "slowest service", color: "#6e7681" }], unit: " ms" },
                  { t: "CPU and memory (%)", series: [{ key: "cpu_avg", label: "CPU avg", color: "#3fb950" }, { key: "memory_avg", label: "memory avg", color: "#a371f7" }], unit: "%" },
                ].map((c, i) => (
                  <div key={c.t} className="chart-box" style={{ borderTop: i > 1 ? "1px solid var(--border-muted)" : 0, borderLeft: i % 2 ? "1px solid var(--border-muted)" : 0 }}>
                    <div className="chart-title"><span className="strong" style={{ color: "var(--fg)" }}>{c.t}</span><Legend series={c.series} /></div>
                    <TimeChart data={points} series={c.series} unit={c.unit} height={150} bands={bands} />
                  </div>
                ))}
              </div>
            )}
          </Box>

          <Box title="Service health" flush actions={<Link to="/services" className="xs">All services</Link>}>
            {health.loading && !health.data ? <Loading /> : health.error ? <ErrorState message={health.error} /> : (
              <div className="table-wrap"><table className="table">
                <thead><tr><th>Service</th><th>Status</th><th className="num">Error rate</th><th className="num">P95 latency</th><th className="num">CPU</th><th className="num">Active anomalies</th></tr></thead>
                <tbody>{health.data?.map((h) => (
                  <tr key={h.name}>
                    <td><Link to={`/services/${h.name}`} className="mono">{h.name}</Link></td>
                    <td><HealthDot status={h.status} text /></td>
                    <td className="num">{fmtNum(h.error_rate, 2)}%</td>
                    <td className="num">{fmtNum(h.p95_latency_ms, 0)} ms</td>
                    <td className="num">{fmtNum(h.cpu_usage)}%</td>
                    <td className="num">{h.active_anomalies ? <span className="warn">{h.active_anomalies}</span> : <span className="subtle">0</span>}</td>
                  </tr>))}</tbody>
              </table></div>
            )}
          </Box>

          <Box title={<span className="row"><ShieldAlert size={14} />Open incidents</span>} flush actions={<Link to="/incidents" className="xs">View all</Link>}>
            {incidents.loading && !incidents.data ? <Loading /> : incidents.data?.items.length ? (
              incidents.data.items.map((i) => <IncidentRow key={i.id} inc={i} reference={ref} />)
            ) : <Empty title="No open incidents" icon={<CheckCircle2 size={24} color="var(--success)" />}><p>Trigger a fault in the simulator to see the pipeline work.</p></Empty>}
          </Box>
        </div>

        <Box title={<span className="row"><Activity size={14} />Recent activity</span>} flush>
          {activity.loading && !activity.data ? <Loading rows={6} /> : activity.data?.length ? (
            <div className="timeline" style={{ padding: "8px 12px" }}>
              {activity.data.map((e, i) => {
                const Icon = ACT_ICON[e.kind as keyof typeof ACT_ICON] ?? Activity;
                return (
                  <div className="tl-item" key={i}>
                    <div className={`tl-badge ${e.kind === "incident" ? "danger" : e.kind === "resolved" ? "done" : ""}`}><Icon size={14} /></div>
                    <div className="tl-body small">
                      {e.incident_id ? <Link to={`/incidents/${e.incident_id}`} style={{ color: "var(--fg)" }}>{e.title}</Link> : <span>{e.title}</span>}
                      <div className="xs muted">{fmtRelative(e.timestamp, ref)}</div>
                    </div>
                  </div>
                );
              })}
            </div>
          ) : <Empty title="No activity yet" />}
        </Box>
      </div>
    </div>
  );
}
