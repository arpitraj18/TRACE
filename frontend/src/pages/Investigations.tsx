import { useState } from "react";
import { Link, useSearchParams } from "react-router-dom";
import { Bot, Play } from "lucide-react";
import { api } from "../services/api";
import { useApi } from "../hooks/useApi";
import { Box, Empty, ErrorState, Loading, Notice, SeverityLabel, Spinner, useToast } from "../components/ui";
import { ReportView } from "../components/Report";
import { ChatPanel } from "../components/Chat";
import type { EvidenceItem } from "../types/api";

/** One entry per source document (retrieval can return two chunks of the same document). */
function uniqueDocs(items: EvidenceItem[], kind: string): EvidenceItem[] {
  const seen = new Set<string>();
  return items.filter((e) => e.kind === kind && !seen.has(String(e.data.slug)) && seen.add(String(e.data.slug)));
}

export default function Investigations() {
  const [params, setParams] = useSearchParams();
  const list = useApi(() => api.incidents({ sort: "newest", page_size: 50 }), []);
  const status = useApi(() => api.status(), []);
  const current = Number(params.get("incident")) || list.data?.items[0]?.id || null;
  const detail = useApi(() => (current ? api.incident(current) : Promise.resolve(undefined)), [current]);
  const [busy, setBusy] = useState(false);
  const toast = useToast();
  const run = async () => {
    if (!current) return;
    setBusy(true);
    try { await api.investigate(current); detail.reload(); toast("success", "Investigation report generated"); }
    catch (e) { toast("error", (e as Error).message); } finally { setBusy(false); }
  };
  const d = detail.data;
  return (
    <div className="stack">
      <div className="page-head"><div><h1 className="page-title">AI Investigations</h1>
        <p className="page-sub">Retrieval-augmented reports that explain the ML findings with cited evidence, runbooks and past incidents.</p></div>
        <div className="row">
          <select className="select" value={current ?? ""} onChange={(e) => setParams({ incident: e.target.value })} aria-label="Incident">
            {list.data?.items.map((i) => <option key={i.id} value={i.id}>{i.number}: {i.title.slice(0, 60)}</option>)}
          </select>
          <button className="btn btn-primary" onClick={run} disabled={busy || !current}><Play size={14} />{busy ? "Generating…" : "Generate report"}</button>
        </div>
      </div>
      {status.data?.llm.mode === "mock" && <Notice kind="warn">Mock mode ({status.data.llm.reason}). Reports and answers are template-generated from the evidence and labelled "Mock". Real LLM output requires API credentials (see Settings).</Notice>}
      {list.error && <ErrorState message={list.error} />}
      {list.data && !list.data.items.length && <Box><Empty title="No incidents to investigate" icon={<Bot size={24} />}><p>Run a fault simulation first.</p></Empty></Box>}
      {busy && <Spinner label="Running the LangGraph workflow…" />}
      {d && (
        <div className="issue-layout">
          <div className="stack">
            {d.latest_report ? <ReportView rep={d.latest_report} /> : <Box><Empty title="No report for this incident yet" icon={<Bot size={24} />}><p>Generate one to see the structured investigation.</p></Empty></Box>}
            <div><h2 className="section-title">Follow-up questions</h2><ChatPanel incidentId={d.id} /></div>
          </div>
          <aside className="issue-side-panel">
            <div className="side-section"><h4>Incident</h4><Link to={`/incidents/${d.id}`} className="strong">{d.number}</Link><div className="small">{d.title}</div>
              <div className="row" style={{ marginTop: 6 }}><SeverityLabel severity={d.severity} /><span className="label">{d.status}</span></div></div>
            <div className="side-section"><h4>Context given to the assistant</h4>
              <div className="small">{d.affected.length} services, {d.anomaly_count} anomalies, {d.evidence.logs.length} log patterns, {d.predictions.length} ranked candidates.</div></div>
            <div className="side-section"><h4>Retrieved runbooks</h4>
              {d.latest_report ? uniqueDocs(d.latest_report.evidence, "document").map((e) => (
                <div key={e.id} className="small"><span className="ref">{e.id}</span> <Link to={`/docs?doc=${String(e.data.slug)}`}>{String(e.data.title)}</Link></div>)) : <span className="small muted">Generate a report to retrieve.</span>}</div>
            <div className="side-section"><h4>Similar historical incidents</h4>
              {d.latest_report ? (uniqueDocs(d.latest_report.evidence, "history").map((e) => (
                <div key={e.id} className="small"><span className="ref">{e.id}</span> <Link to={`/docs?doc=${String(e.data.slug)}`}>{String(e.data.title)}</Link></div>)))
                : <span className="small muted">Generate a report to retrieve.</span>}</div>
            <div className="side-section xs muted">Statement labels: Observed = in telemetry or logs; ML prediction = model output; Hypothesis = unverified interpretation; Action = suggested step.</div>
          </aside>
        </div>
      )}
      {detail.loading && !d && current && <Loading />}
    </div>
  );
}
