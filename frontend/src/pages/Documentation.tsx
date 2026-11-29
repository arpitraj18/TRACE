import { FormEvent, useState } from "react";
import { useSearchParams } from "react-router-dom";
import { BookOpen, FileText, History, Search } from "lucide-react";
import { api } from "../services/api";
import { useApi } from "../hooks/useApi";
import { Box, Empty, ErrorState, Loading, Notice, Tabs } from "../components/ui";
import { Markdown } from "../components/Markdown";
import type { SearchResponse } from "../types/api";

type Tab = "browse" | "search";
const TYPE_LABEL: Record<string, string> = { runbook: "Runbook", postmortem: "Postmortem", incident: "Resolved incident" };

export default function Documentation() {
  const [params, setParams] = useSearchParams();
  const [tab, setTab] = useState<Tab>("browse");
  const docs = useApi(() => api.runbooks(), []);
  const slug = params.get("doc") ?? (docs.data?.find((d) => d.doc_type === "runbook") ?? docs.data?.[0])?.slug ?? "";
  const doc = useApi(() => (slug ? api.runbook(slug) : Promise.resolve(undefined)), [slug]);
  const [q, setQ] = useState("database connection pool exhausted on payment-service");
  const [res, setRes] = useState<SearchResponse | null>(null);
  const [err, setErr] = useState<string | null>(null);
  const search = async (e: FormEvent) => {
    e.preventDefault();
    try { setErr(null); setRes(await api.search(q, 8)); } catch (x) { setErr((x as Error).message); }
  };
  const groups = ["runbook", "postmortem", "incident"].map((t) => ({ t, items: docs.data?.filter((d) => d.doc_type === t) ?? [] }));
  return (
    <div className="stack">
      <div className="page-head"><div><h1 className="page-title">Documentation</h1>
        <p className="page-sub">The knowledge base the AI assistant retrieves from: hand-written runbooks, fictional postmortems, and incidents resolved in TRACE.</p></div></div>
      <Tabs<Tab> value={tab} onChange={setTab} tabs={[
        { key: "browse", label: "Browse", icon: <BookOpen size={14} />, count: docs.data?.length },
        { key: "search", label: "Test retrieval", icon: <Search size={14} /> },
      ]} />
      {tab === "browse" ? (
        <div className="issue-layout split-300">
          <Box flush title="Documents">
            {docs.loading && !docs.data ? <Loading /> : docs.error ? <ErrorState message={docs.error} /> : groups.map(({ t, items }) => items.length > 0 && (
              <div key={t}>
                <div className="box-row xs muted strong" style={{ background: "var(--bg-subtle)" }}>{TYPE_LABEL[t]}s</div>
                {items.map((d) => (
                  <button key={d.slug} onClick={() => setParams({ doc: d.slug })} className="box-row hover row"
                    style={{ width: "100%", border: 0, borderTop: "1px solid var(--border-muted)", textAlign: "left", font: "inherit", cursor: "pointer", color: "var(--fg)", background: slug === d.slug ? "var(--bg-elevated)" : "transparent" }}>
                    {t === "runbook" ? <FileText size={14} color="var(--fg-muted)" /> : <History size={14} color="var(--fg-muted)" />}
                    <span className="small grow truncate">{d.title}</span><span className="counter" data-tip="chunks">{d.chunk_count}</span>
                  </button>))}
              </div>))}
          </Box>
          <div className="stack">
            {doc.data ? (
              <Box flush title={<span className="mono small">{doc.data.source_path || doc.data.slug}</span>}
                actions={<span className="xs muted">{doc.data.chunk_count} chunks · {doc.data.embedding_provider}</span>}>
                <div className="box-body"><Markdown source={doc.data.content} /></div>
                {doc.data.services.length > 0 && <div className="box-footer row-wrap">Services: {doc.data.services.map((s) => <span key={s} className="label label-mono">{s}</span>)}</div>}
              </Box>
            ) : doc.loading ? <Loading /> : <Box><Empty title="Select a document" /></Box>}
          </div>
        </div>
      ) : (
        <div className="stack">
          <Notice>Hybrid retrieval combines vector similarity (meaning) with PostgreSQL full-text search (exact words), then merges the two rankings with Reciprocal Rank Fusion. Each hit shows both ranks.</Notice>
          <form className="row" onSubmit={search}>
            <input className="input grow" value={q} onChange={(e) => setQ(e.target.value)} aria-label="Retrieval query" />
            <button className="btn btn-primary" type="submit"><Search size={14} />Search</button>
          </form>
          {err && <ErrorState message={err} />}
          {res && res.embeddings_are_mock && <Notice kind="warn">Embeddings are in mock mode ({res.embedding_provider}): vectors come from word hashing, so "semantic" search here only matches shared words. Configure an embedding API for true semantic similarity.</Notice>}
          {res && (
            <Box flush title={`${res.hits.length} results`}>
              {res.hits.length ? res.hits.map((h, i) => (
                <div key={h.chunk_id} className="box-row">
                  <div className="spread"><div className="row"><span className="mono muted xs">#{i + 1}</span><span className="strong small">{h.title}</span><span className="label">{TYPE_LABEL[h.doc_type]}</span></div>
                    <span className="mono xs muted">vector #{h.vector_rank ?? "–"} · keyword #{h.keyword_rank ?? "–"} · RRF {h.rrf_score.toFixed(4)}</span></div>
                  <div className="xs muted mono" style={{ margin: "2px 0 4px" }}>{h.ref} · {h.heading}</div>
                  <p className="small">{h.content.length > 320 ? `${h.content.slice(0, 320)}…` : h.content}</p>
                </div>)) : <Empty title="No matches" />}
            </Box>
          )}
        </div>
      )}
    </div>
  );
}
