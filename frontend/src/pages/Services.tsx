import { Link } from "react-router-dom";
import { Server } from "lucide-react";
import { api } from "../services/api";
import { useApi } from "../hooks/useApi";
import { useRefreshSignal } from "../components/Layout";
import { Box, ErrorState, HealthDot, Loading } from "../components/ui";
import { fmtNum, fmtRelative } from "../hooks/format";

export default function Services() {
  const health = useApi(() => api.serviceHealth(60), [], 15000);
  const summary = useApi(() => api.summary(), []);
  useRefreshSignal(health.reload);
  const ref = summary.data?.data_through ? new Date(summary.data.data_through).getTime() : Date.now();
  return (
    <div className="stack">
      <div className="page-head"><div><h1 className="page-title">Services</h1>
        <p className="page-sub">Each service is shown like a repository: its health, recent activity and dependencies. Metrics cover the last hour.</p></div></div>
      <Box flush title={`${health.data?.length ?? 0} services`}>
        {health.loading && !health.data ? <Loading rows={6} /> : health.error ? <ErrorState message={health.error} onRetry={health.reload} /> :
          health.data?.map((s) => (
            <div key={s.name} className="issue-row">
              <div className="issue-icon"><Server size={16} color="var(--fg-muted)" /></div>
              <div className="grow">
                <div className="row-wrap">
                  <Link to={`/services/${s.name}`} className="issue-title mono">{s.name}</Link>
                  <span className="label">{s.tier}</span>
                  {s.open_incidents > 0 && <span className="label label-high">{s.open_incidents} open incident{s.open_incidents > 1 ? "s" : ""}</span>}
                </div>
                <p className="small muted" style={{ marginTop: 2 }}>{s.description}</p>
                <div className="issue-meta">
                  <span><HealthDot status={s.status} text /></span>
                  <span>error rate <span className="mono">{fmtNum(s.error_rate, 2)}%</span></span>
                  <span>p95 <span className="mono">{fmtNum(s.p95_latency_ms, 0)} ms</span></span>
                  <span>{s.active_anomalies} active anomalies</span>
                  <span>calls: {s.dependencies.length ? s.dependencies.join(", ") : "none"}</span>
                  <span>updated {fmtRelative(s.last_activity, ref)}</span>
                </div>
              </div>
            </div>
          ))}
      </Box>
    </div>
  );
}
