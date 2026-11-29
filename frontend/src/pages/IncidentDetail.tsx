import { useState } from "react";
import { Link, useParams } from "react-router-dom";
import { Bot, CheckCircle2, CircleDot, GitBranch, Play, RotateCcw, ShieldAlert } from "lucide-react";
import { api } from "../services/api";
import { useApi } from "../hooks/useApi";
import { useRefreshSignal } from "../components/Layout";
import { Box, ConfirmDialog, ErrorState, Loading, Notice, SeverityLabel, Spinner, useToast } from "../components/ui";
import { IncidentTimeline, RootCauseRanking } from "../components/Incident";
import { ReportView } from "../components/Report";
import { ChatPanel } from "../components/Chat";
import { Legend, SERVICE_COLORS, TimeChart } from "../components/Charts";
import { fmtDuration, fmtTime, METRIC_LABELS } from "../hooks/format";

export default function IncidentDetail() {
  const id = Number(useParams().id);
  const inc = useApi(() => api.incident(id), [id]);
  const status = useApi(() => api.status(), []);
  const [busy, setBusy] = useState<"" | "analyze" | "investigate" | "status">("");
  const [confirm, setConfirm] = useState(false);
  const toast = useToast();
  useRefreshSignal(inc.reload);
  const d = inc.data;
  const around = useApi(() => d ? api.telemetry({
    start: new Date(new Date(d.start_time).getTime() - 8 * 60000).toISOString(),
    end: new Date(new Date(d.end_time).getTime() + 4 * 60000).toISOString(), page_size: 500,
  }) : Promise.resolve(undefined), [d?.id]);

  const act = async (kind: "analyze" | "investigate") => {
    setBusy(kind);
    try {
      if (kind === "analyze") { await api.analyze(id); toast("success", "Root cause ranking updated"); }
      else { const r = await api.investigate(id); toast(r.mode === "mock" ? "info" : "success", r.mode === "mock" ? "Report generated (mock template)" : "Investigation report generated"); }
      inc.reload();
    } catch (e) { toast("error", (e as Error).message); } finally { setBusy(""); }
  };
  const setStatus = async (s: "open" | "resolved" | "investigating") => {
    setBusy("status"); setConfirm(false);
    try { await api.setIncidentStatus(id, s); toast("success", s === "resolved" ? "Incident resolved and added to history" : `Incident marked ${s}`); inc.reload(); }
    catch (e) { toast("error", (e as Error).message); } finally { setBusy(""); }
  };

  if (inc.error) return <ErrorState message={inc.error} onRetry={inc.reload} />;
  if (!d) return <Loading rows={6} />;
  const top = d.predictions[0];
  const gt = d.ground_truth?.target_service ?? null;
  // Metric chart: the top metric of the first affected services over the incident window.
  const focus = d.affected.slice(0, 3);
  const metric = focus[0]?.top_metric || "latency_ms";
  const rows = new Map<string, Record<string, any>>();
  around.data?.items.filter((r) => focus.some((f) => f.service === r.service)).forEach((r) => {
    const row = rows.get(r.timestamp) ?? { timestamp: r.timestamp };
    row[r.service] = (r as unknown as Record<string, number>)[metric];
    rows.set(r.timestamp, row);
  });
  const series = focus.map((f) => ({ key: f.service, label: f.service, color: SERVICE_COLORS[f.service] ?? "#8b949e" }));

  return (
    <div className="stack" style={{ gap: 20 }}>
      <div>
        <div className="spread" style={{ alignItems: "flex-start" }}>
          <h1 className="page-title">{d.title} <span className="num">{d.number}</span></h1>
          <Link to="/simulator" className="btn btn-sm">Simulate another fault</Link>
        </div>
        <div className="row-wrap" style={{ marginTop: 10, paddingBottom: 16, borderBottom: "1px solid var(--border-muted)" }}>
          <span className={`state state-${d.status}`}>{d.status === "resolved" ? <CheckCircle2 size={16} /> : <CircleDot size={16} />}{d.status[0].toUpperCase() + d.status.slice(1)}</span>
          <SeverityLabel severity={d.severity} />
          <span className="small muted">Detected <span className="mono">{fmtTime(d.start_time, true)}</span> UTC · lasted {fmtDuration(d.duration_seconds)} · {d.anomaly_count} anomalies across {d.affected.length} services</span>
        </div>
      </div>

      <div className="issue-layout">
        <div className="stack" style={{ gap: 20 }}>
          <div className="comment">
            <div className="comment-head"><span className="avatar"><ShieldAlert size={13} /></span>
              <span className="strong" style={{ color: "var(--fg)" }}>TRACE detector</span><span>opened this incident</span>
              <span style={{ marginLeft: "auto" }} className="label label-success">Observed facts</span></div>
            <div className="comment-body stack-sm">
              <p>{d.summary}</p>
              <div className="table-wrap"><table className="table table-dense">
                <thead><tr><th>Service</th><th>First anomaly</th><th className="num">Anomalous samples</th><th className="num">Peak score</th><th>Main symptom</th></tr></thead>
                <tbody>{d.affected.map((a) => (
                  <tr key={a.service}><td><Link to={`/services/${a.service}`} className="mono">{a.service}</Link></td>
                    <td className="mono">{fmtTime(a.first_anomaly_at)}</td><td className="num">{a.anomaly_count}</td>
                    <td className="num">{a.max_score.toFixed(3)}</td><td>{METRIC_LABELS[a.top_metric] ?? a.top_metric}</td></tr>))}</tbody>
              </table></div>
            </div>
            <div className="chart-box" style={{ borderTop: "1px solid var(--border-muted)" }}>
              <div className="chart-title"><span className="strong" style={{ color: "var(--fg)" }}>{METRIC_LABELS[metric]} around the incident</span><Legend series={series} /></div>
              <TimeChart data={[...rows.values()]} series={series} height={170} bands={[{ start: d.start_time, end: d.end_time }]} />
            </div>
          </div>

          <Box title={<span className="row"><GitBranch size={14} />Root cause analysis</span>} flush
            actions={<><span className="label label-accent">ML prediction</span>
              <button className="btn btn-sm" onClick={() => act("analyze")} disabled={!!busy}><RotateCcw size={12} />{busy === "analyze" ? "Ranking…" : "Re-run"}</button></>}
            footer={top ? `${top.model_name}. Scores rank the candidates; they are not calibrated probabilities. Bars show each feature's contribution (log-odds) to the leading candidates.` : undefined}>
            <RootCauseRanking predictions={d.predictions} groundTruth={gt} />
          </Box>

          <Box title="Investigation evidence" flush actions={<span className="label label-success">Observed facts</span>}>
            <div className="box-row"><h4 className="xs muted" style={{ marginBottom: 6 }}>Warning and error logs (most frequent first, deduplicated)</h4>
              {d.evidence.logs.length ? d.evidence.logs.map((l) => (
                <div className="log-line" key={l.id} style={{ paddingLeft: 0, paddingRight: 0 }}>
                  <span className="subtle">{fmtTime(l.timestamp)}</span><span className={`sevc sev-${l.severity}`}>{l.severity}</span>
                  <span className="svc muted truncate">{l.service}</span>
                  <span className="msg">{l.message}{l.count > 1 && <span className="subtle"> ×{l.count}</span>}</span>
                </div>)) : <p className="small muted">No warning or error logs in the incident window.</p>}
            </div>
            <div className="box-row"><h4 className="xs muted" style={{ marginBottom: 6 }}>Traces with failing spans</h4>
              {d.evidence.traces.length ? d.evidence.traces.map((t) => (
                <div key={t.trace_id} className="small row-wrap" style={{ padding: "2px 0" }}>
                  <span className="mono accent">{t.trace_id.slice(0, 16)}</span><span className="muted">{t.error_spans} failing span(s) in</span>
                  <span className="mono">{t.failing_services.join(", ")}</span></div>)) : <p className="small muted">No failing traces recorded.</p>}
            </div>
            <div className="box-row"><h4 className="xs muted" style={{ marginBottom: 6 }}>Deployments near the incident</h4>
              {d.evidence.deployments.length ? d.evidence.deployments.map((g, i) => (
                <div key={i} className="small"><span className="mono">{fmtTime(g.timestamp)}</span> {g.service} <span className="mono">{g.version}</span></div>))
                : <p className="small muted">No deployments in the 30 minutes before the incident.</p>}
            </div>
            <div className="box-row"><h4 className="xs muted" style={{ marginBottom: 6 }}>Dependencies between involved services</h4>
              <div className="tag-list">{d.evidence.dependencies.filter((e) => d.evidence.involved_services.includes(e.caller) && d.evidence.involved_services.includes(e.callee))
                .map((e) => <span key={e.caller + e.callee} className="label label-mono">{e.caller} → {e.callee}</span>)}</div>
            </div>
          </Box>

          <div>
            <div className="spread" style={{ marginBottom: 10 }}>
              <h2 className="section-title row" style={{ margin: 0 }}><Bot size={16} />AI investigation</h2>
              <button className="btn btn-primary" onClick={() => act("investigate")} disabled={!!busy}>
                <Play size={14} />{busy === "investigate" ? "Generating…" : d.latest_report ? "Regenerate report" : "Generate investigation report"}</button>
            </div>
            {status.data?.llm.mode === "mock" && !d.latest_report && (
              <div style={{ marginBottom: 12 }}><Notice kind="warn">Mock mode: no LLM API key is configured, so reports and answers are assembled by a deterministic template from the evidence and are labelled as such. Set <code>LLM_PROVIDER</code> and <code>LLM_API_KEY</code> for AI-written reports.</Notice></div>
            )}
            {busy === "investigate" && <div style={{ marginBottom: 12 }}><Spinner label="Running workflow: load context → retrieve → prepare evidence → generate → validate" /></div>}
            {d.latest_report ? <ReportView rep={d.latest_report} /> : <Box><p className="small muted">No report yet. The assistant explains the ML findings using retrieved runbooks and past incidents; it does not decide the root cause itself.</p></Box>}
          </div>

          <div><h2 className="section-title">Follow-up questions</h2><ChatPanel incidentId={d.id} /></div>
        </div>

        <aside className="issue-side-panel">
          <div className="side-section"><h4>Leading root cause candidate</h4>
            {top ? <><span className="mono strong">{top.service}</span><div className="xs muted">ranking score {top.score.toFixed(3)} · model prediction</div></> : <span className="muted">Not analysed</span>}</div>
          {d.ground_truth && (
            <div className="side-section"><h4>Simulation ground truth</h4>
              <div className="small">Injected <span className="mono">{d.ground_truth.fault_type}</span> into <span className="mono">{d.ground_truth.target_service}</span></div>
              {top && <div className="xs" style={{ marginTop: 4 }}>{top.service === gt ? <span className="ok">Model top-1 matches the injected fault</span> : <span className="bad">Model top-1 differs from the injected fault</span>}</div>}
              <div className="xs muted" style={{ marginTop: 4 }}>Shown for evaluation only; the model never sees it.</div></div>
          )}
          <div className="side-section"><h4>Affected services</h4><div className="tag-list">{d.services.map((s) => <Link key={s} to={`/services/${s}`} className="label label-mono">{s}</Link>)}</div></div>
          <div className="side-section"><h4>Detection</h4><span className="small">{d.detection_method.replace("_", " ")}</span></div>
          <div className="side-section"><h4>Timeline</h4><IncidentTimeline events={d.timeline} /></div>
          <div className="side-section stack-sm"><h4>Actions</h4>
            {d.status !== "resolved" ? (
              <>
                {d.status === "open" && <button className="btn btn-sm" onClick={() => setStatus("investigating")} disabled={!!busy}>Mark as investigating</button>}
                <button className="btn btn-sm" onClick={() => setConfirm(true)} disabled={!!busy}><CheckCircle2 size={12} color="var(--done)" />Resolve incident</button>
              </>
            ) : <button className="btn btn-sm" onClick={() => setStatus("open")} disabled={!!busy}>Reopen incident</button>}
          </div>
        </aside>
      </div>
      <ConfirmDialog open={confirm} title={`Resolve ${d.number}?`} confirmLabel="Resolve incident"
        body="Resolving closes the incident and adds it to the knowledge base as a historical incident, so the assistant can reference it in future investigations. You can reopen it later."
        onConfirm={() => setStatus("resolved")} onCancel={() => setConfirm(false)} />
    </div>
  );
}
