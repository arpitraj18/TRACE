import { FormEvent, useEffect, useState } from "react";
import { useSearchParams } from "react-router-dom";
import { CheckCircle2, CircleDot, Search } from "lucide-react";
import { api } from "../services/api";
import { useApi } from "../hooks/useApi";
import { useRefreshSignal } from "../components/Layout";
import { Empty, ErrorState, Loading, Pagination } from "../components/ui";
import { IncidentRow } from "../components/Incident";

export default function Incidents() {
  const [params, setParams] = useSearchParams();
  const status = params.get("status") ?? "open";
  const severity = params.get("severity") ?? "";
  const service = params.get("service") ?? "";
  const sort = params.get("sort") ?? "newest";
  const q = params.get("q") ?? "";
  const page = Number(params.get("page") ?? 1);
  const [text, setText] = useState(q);
  useEffect(() => setText(q), [q]);
  const set = (k: string, v: string) => {
    const next = new URLSearchParams(params);
    if (v) next.set(k, v); else next.delete(k);
    if (k !== "page") next.delete("page");
    setParams(next);
  };
  const list = useApi(() => api.incidents({ status: q ? undefined : status, severity, service, sort, q, page, page_size: 25 }),
    [status, severity, service, sort, q, page], 20000);
  const openCount = useApi(() => api.incidents({ status: "open", page_size: 1 }), [list.data]);
  const closedCount = useApi(() => api.incidents({ status: "closed", page_size: 1 }), [list.data]);
  const services = useApi(() => api.serviceHealth(), []);
  const summary = useApi(() => api.summary(), []);
  useRefreshSignal(list.reload);
  const ref = summary.data?.data_through ? new Date(summary.data.data_through).getTime() : Date.now();
  const submit = (e: FormEvent) => { e.preventDefault(); set("q", text.trim()); };

  return (
    <div className="stack">
      <div className="page-head"><div><h1 className="page-title">Incidents</h1>
        <p className="page-sub">Groups of related anomalies, each with a root-cause ranking. Like issues: open until someone resolves them.</p></div></div>
      <form className="search" style={{ width: "100%", height: 32, marginLeft: 0 }} onSubmit={submit} role="search">
        <Search size={14} /><input value={text} onChange={(e) => setText(e.target.value)} placeholder="Search by title, summary or INC-0001" aria-label="Search incidents" />
        {q && <button type="button" className="btn btn-sm btn-invisible" onClick={() => { setText(""); set("q", ""); }}>Clear</button>}
      </form>
      <section className="box">
        <div className="box-header" style={{ flexWrap: "wrap" }}>
          <div className="row" style={{ gap: 16 }}>
            <button className={`btn btn-invisible btn-sm ${status === "open" && !q ? "strong" : ""}`} style={{ color: status === "open" && !q ? "var(--fg)" : undefined }} onClick={() => set("status", "open")}>
              <CircleDot size={14} />{openCount.data?.total ?? "–"} Open</button>
            <button className={`btn btn-invisible btn-sm`} style={{ color: status === "closed" && !q ? "var(--fg)" : undefined }} onClick={() => set("status", "closed")}>
              <CheckCircle2 size={14} />{closedCount.data?.total ?? "–"} Resolved</button>
          </div>
          <div className="row-wrap">
            <select className="select" value={severity} onChange={(e) => set("severity", e.target.value)} aria-label="Severity filter">
              <option value="">Severity</option>{["critical", "high", "medium", "low"].map((s) => <option key={s}>{s}</option>)}
            </select>
            <select className="select" value={service} onChange={(e) => set("service", e.target.value)} aria-label="Service filter">
              <option value="">Service</option>{services.data?.map((s) => <option key={s.name}>{s.name}</option>)}
            </select>
            <select className="select" value={sort} onChange={(e) => set("sort", e.target.value)} aria-label="Sort">
              <option value="newest">Newest</option><option value="oldest">Oldest</option><option value="severity">Severity</option>
            </select>
          </div>
        </div>
        {q && <div className="box-row small muted">Search results for <span className="mono">{q}</span> across open and resolved incidents.</div>}
        {list.loading && !list.data ? <Loading rows={5} /> : list.error ? <ErrorState message={list.error} onRetry={list.reload} /> :
          list.data?.items.length ? list.data.items.map((i) => <IncidentRow key={i.id} inc={i} reference={ref} />) :
            <Empty title={q ? "No incidents match your search" : status === "open" ? "No open incidents" : "No resolved incidents"}>
              <p>{status === "open" ? "Incidents appear here when correlated anomalies are detected." : "Resolve an incident from its detail page."}</p>
            </Empty>}
        {list.data && <Pagination page={page} pageSize={25} total={list.data.total} onPage={(p) => set("page", String(p))} />}
      </section>
    </div>
  );
}
