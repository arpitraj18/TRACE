import { useState } from "react";
import { CheckCircle2, RefreshCw, XCircle } from "lucide-react";
import { api } from "../services/api";
import { useApi } from "../hooks/useApi";
import { Box, ConfirmDialog, ErrorState, Loading, Notice, useToast } from "../components/ui";
import { fmtTime } from "../hooks/format";

function Ok({ ok, text }: { ok: boolean; text: string }) {
  return <span className="row">{ok ? <CheckCircle2 size={14} color="var(--success)" /> : <XCircle size={14} color="var(--attention)" />}{text}</span>;
}

export default function SettingsPage() {
  const st = useApi(() => api.status(), []);
  const [confirm, setConfirm] = useState(false);
  const [busy, setBusy] = useState(false);
  const toast = useToast();
  const reindex = async (force: boolean) => {
    setConfirm(false); setBusy(true);
    try { const r = await api.reindex(force); toast("success", `Knowledge base: ${r.documents} documents, ${r.changed} re-embedded`); st.reload(); }
    catch (e) { toast("error", (e as Error).message); } finally { setBusy(false); }
  };
  if (st.error) return <ErrorState message={st.error} onRetry={st.reload} />;
  if (!st.data) return <Loading rows={8} />;
  const s = st.data;
  const m = s.models;
  return (
    <div className="stack">
      <div className="page-head"><div><h1 className="page-title">Settings</h1>
        <p className="page-sub">Runtime configuration, read from environment variables. Change values in <code>.env</code> and restart the backend.</p></div></div>
      {s.llm.mode === "mock" && <Notice kind="warn">The AI assistant is in mock mode because {s.llm.reason}. To use a real model set <code>LLM_PROVIDER=anthropic</code> (or <code>openai</code>), <code>LLM_API_KEY</code> and <code>LLM_MODEL</code>. Embeddings use <code>EMBEDDING_PROVIDER=openai</code> with <code>EMBEDDING_API_KEY</code>; re-index the knowledge base afterwards.</Notice>}
      <Box title="System" flush>
        <dl className="kv box-body">
          <dt>Version</dt><dd className="mono">{s.app} {s.version} ({s.environment})</dd>
          <dt>Database</dt><dd><Ok ok text={`${s.database.dialect}${s.database.pgvector ? `, pgvector ${s.database.pgvector}` : ""}`} /></dd>
          <dt>Background jobs</dt><dd>{s.job_backend === "redis" ? <Ok ok={!!s.redis.reachable} text={`Redis queue (${s.redis.reachable ? "reachable" : "unreachable"})`} /> : <Ok ok text="Inline (thread in API process)" />}</dd>
          <dt>Data through</dt><dd className="mono">{fmtTime(s.data_through, true)} UTC</dd>
        </dl>
      </Box>
      <Box title="Machine learning" flush>
        <dl className="kv box-body">
          <dt>Incident detector</dt><dd className="mono">{s.detection_method}</dd>
          <dt>Isolation Forest</dt><dd>{m.isolation_forest.loaded ? <Ok ok text={`loaded, threshold ${m.isolation_forest.threshold.toFixed(4)}, trained on ${m.isolation_forest.training_rows} normal samples`} /> : <Ok ok={false} text="missing: run python ml/train_anomaly_model.py" />}</dd>
          <dt>Root-cause model</dt><dd>{m.root_cause.loaded ? <Ok ok text={`${m.root_cause.model_name}, ${m.root_cause.training_incidents} training incidents`} /> : <Ok ok={false} text="missing: heuristic fallback in use" />}</dd>
        </dl>
      </Box>
      <Box title="Generative AI" flush actions={<button className="btn btn-sm" onClick={() => setConfirm(true)} disabled={busy}><RefreshCw size={12} />{busy ? "Re-indexing…" : "Re-embed knowledge base"}</button>}>
        <dl className="kv box-body">
          <dt>LLM</dt><dd><Ok ok={s.llm.mode === "llm"} text={s.llm.mode === "llm" ? `${s.llm.provider} / ${s.llm.model}` : "mock (template responses, clearly labelled)"} /></dd>
          <dt>Embeddings</dt><dd><Ok ok={s.embeddings.mode === "api"} text={`${s.embeddings.provider}, ${s.embeddings.dimensions} dimensions`} /></dd>
          <dt>Knowledge base</dt><dd>{s.knowledge_base.documents} documents, {s.knowledge_base.chunks} chunks</dd>
        </dl>
      </Box>
      <ConfirmDialog open={confirm} title="Re-embed every document?" confirmLabel="Re-embed all"
        body="All runbook chunks will be embedded again with the current embedding provider. With a paid API this costs a small amount per run."
        onConfirm={() => reindex(true)} onCancel={() => setConfirm(false)} />
    </div>
  );
}
