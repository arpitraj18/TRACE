import { useState } from "react";
import { api } from "../services/api";
import { useApi } from "../hooks/useApi";
import { fmtTime } from "../hooks/format";
import { Empty, ErrorState, Loading, Pagination } from "./ui";

export function LogsTable({ service, minutes = 60 }: { service?: string; minutes?: number }) {
  const [severity, setSeverity] = useState("");
  const [q, setQ] = useState("");
  const [query, setQuery] = useState("");
  const [page, setPage] = useState(1);
  const logs = useApi(() => api.logs({ service, severity, q: query, minutes, page, page_size: 50 }),
    [service, severity, query, minutes, page]);
  return (
    <section className="box">
      <div className="box-header">
        <form className="row-wrap" onSubmit={(e) => { e.preventDefault(); setPage(1); setQuery(q); }}>
          <select className="select" value={severity} onChange={(e) => { setSeverity(e.target.value); setPage(1); }} aria-label="Severity">
            <option value="">All severities</option><option value="WARN,ERROR,CRITICAL">Warnings and errors</option>
            <option value="ERROR,CRITICAL">Errors only</option><option value="INFO">Info</option>
          </select>
          <input className="input" placeholder="Filter messages" value={q} onChange={(e) => setQ(e.target.value)} aria-label="Filter log messages" />
          <button className="btn btn-sm" type="submit">Filter</button>
        </form>
        <span className="xs muted">{logs.data?.total ?? 0} lines</span>
      </div>
      {logs.loading && !logs.data ? <Loading /> : logs.error ? <ErrorState message={logs.error} /> :
        logs.data?.items.length ? (
          <div>{logs.data.items.map((l) => (
            <div className="log-line" key={l.id}>
              <span className="subtle">{fmtTime(l.timestamp)}</span>
              <span className={`sevc sev-${l.severity}`}>{l.severity}</span>
              <span className="svc muted truncate">{l.service}</span>
              <span className="msg">{l.message}{l.trace_id && <span className="subtle"> trace={l.trace_id.slice(0, 12)}</span>}</span>
            </div>))}</div>
        ) : <Empty title="No log lines match" />}
      {logs.data && <Pagination page={page} pageSize={50} total={logs.data.total} onPage={setPage} />}
    </section>
  );
}

export function TracesTable({ service, minutes = 60 }: { service?: string; minutes?: number }) {
  const [errorsOnly, setErrorsOnly] = useState(true);
  const [traceId, setTraceId] = useState<string | null>(null);
  const spans = useApi(() => api.traces({ service, minutes, status_code: errorsOnly ? "ERROR" : undefined, page_size: 40 }),
    [service, minutes, errorsOnly]);
  const trace = useApi(() => (traceId ? api.traces({ trace_id: traceId, page_size: 50 }) : Promise.resolve(undefined)), [traceId]);
  return (
    <div className="stack">
      <section className="box">
        <div className="box-header">
          <label className="row small"><input type="checkbox" checked={errorsOnly} onChange={(e) => setErrorsOnly(e.target.checked)} />Failing spans only</label>
          <span className="xs muted">{spans.data?.total ?? 0} spans · select a trace ID to see its call tree</span>
        </div>
        {spans.loading && !spans.data ? <Loading /> : spans.error ? <ErrorState message={spans.error} /> : spans.data?.items.length ? (
          <div className="table-wrap"><table className="table table-dense">
            <thead><tr><th>Start</th><th>Trace ID</th><th>Service</th><th>Operation</th><th className="num">Duration</th><th>Status</th></tr></thead>
            <tbody>{spans.data.items.map((s) => (
              <tr key={s.id}>
                <td className="mono subtle">{fmtTime(s.start_time)}</td>
                <td><button className="ref" onClick={() => setTraceId(s.trace_id)}>{s.trace_id.slice(0, 16)}</button></td>
                <td className="mono">{s.service}</td><td className="mono muted">{s.operation}</td>
                <td className="num">{s.duration_ms.toFixed(1)} ms</td>
                <td>{s.status_code === "ERROR" ? <span className="label label-critical">ERROR</span> : <span className="label">OK</span>}</td>
              </tr>))}</tbody>
          </table></div>
        ) : <Empty title="No spans in this range" />}
      </section>
      {traceId && trace.data && (
        <section className="box">
          <div className="box-header"><h3>Trace <span className="mono">{traceId}</span></h3><button className="btn btn-sm" onClick={() => setTraceId(null)}>Close</button></div>
          <TraceTree spans={trace.data.items} />
        </section>
      )}
    </div>
  );
}

function TraceTree({ spans }: { spans: import("../types/api").Span[] }) {
  const byParent = new Map<string | null, typeof spans>();
  spans.forEach((s) => byParent.set(s.parent_span_id, [...(byParent.get(s.parent_span_id) ?? []), s]));
  const root = spans.find((s) => !s.parent_span_id);
  if (!root) return <Empty title="Incomplete trace" />;
  const t0 = new Date(root.start_time).getTime();
  const total = Math.max(root.duration_ms, 1);
  const rows: { s: typeof root; depth: number }[] = [];
  const walk = (s: typeof root, depth: number) => { rows.push({ s, depth }); (byParent.get(s.span_id) ?? []).forEach((c) => walk(c, depth + 1)); };
  walk(root, 0);
  return (
    <div style={{ padding: "8px 0" }}>
      {rows.map(({ s, depth }) => {
        const left = ((new Date(s.start_time).getTime() - t0) / total) * 100;
        return (
          <div key={s.span_id} className="row small" style={{ padding: "3px 16px" }}>
            <span className="mono truncate" style={{ width: 230, paddingLeft: depth * 16 }}>{s.service}</span>
            <div className="grow" style={{ position: "relative", height: 10, background: "var(--bg-subtle)", borderRadius: 2 }}>
              <div style={{ position: "absolute", left: `${Math.min(left, 99)}%`, width: `${Math.max(0.6, (s.duration_ms / total) * 100)}%`, top: 0, bottom: 0, borderRadius: 2, background: s.status_code === "ERROR" ? "var(--danger)" : "var(--accent)" }} />
            </div>
            <span className="mono xs" style={{ width: 80, textAlign: "right" }}>{s.duration_ms.toFixed(1)} ms</span>
          </div>
        );
      })}
    </div>
  );
}
