import { FormEvent, useState } from "react";
import { Bot, Send, User } from "lucide-react";
import type { ChatMessage } from "../types/api";
import { api } from "../services/api";
import { useApi } from "../hooks/useApi";
import { fmtTime } from "../hooks/format";
import { ErrorState, Loading, useToast } from "./ui";

const SUGGESTIONS = [
  "Why was the leading candidate ranked first?", "What evidence supports this prediction?",
  "Have similar incidents happened before?", "Which services were affected?", "What should I investigate next?",
];

function MessageView({ m }: { m: ChatMessage }) {
  const ai = m.role === "assistant";
  return (
    <div className={`comment ${ai ? "ai" : ""}`}>
      <div className={`comment-head ${ai ? "ai" : ""}`}>
        <span className="avatar">{ai ? <Bot size={13} /> : <User size={13} />}</span>
        <span className="strong" style={{ color: "var(--fg)" }}>{ai ? "TRACE assistant" : "You"}</span>
        <span className="mono xs">{fmtTime(m.created_at)} UTC</span>
        {ai && <span style={{ marginLeft: "auto" }} className={`label ${m.mode === "mock" ? "label-medium" : "label-accent"}`}>{m.mode === "mock" ? "Mock" : "LLM"}</span>}
        {ai && !m.grounded && <span className="label label-high" data-tip="No valid evidence references in this answer">ungrounded</span>}
      </div>
      <div className="comment-body chat-text">{m.content}</div>
      {ai && m.evidence_refs.length > 0 && (
        <div className="box-footer">
          {m.evidence_refs.map((r) => (
            <div key={r.id} className="xs" style={{ padding: "2px 0" }}>
              <span className="ref">{r.id}</span> <span className="muted mono">{r.source}</span>{" "}
              <span>{r.text.length > 160 ? `${r.text.slice(0, 160)}…` : r.text}</span>
            </div>
          ))}
        </div>
      )}
    </div>
  );
}

export function ChatPanel({ incidentId }: { incidentId: number }) {
  const history = useApi(() => api.chatHistory(incidentId), [incidentId]);
  const [text, setText] = useState("");
  const [busy, setBusy] = useState(false);
  const toast = useToast();
  const send = async (message: string) => {
    if (!message.trim() || busy) return;
    setBusy(true);
    try {
      await api.chat(incidentId, message.trim());
      setText("");
      history.reload();
    } catch (e) {
      toast("error", (e as Error).message);
    } finally {
      setBusy(false);
    }
  };
  const onSubmit = (e: FormEvent) => { e.preventDefault(); send(text); };
  return (
    <div className="stack">
      {history.loading && !history.data && <Loading />}
      {history.error && <ErrorState message={history.error} onRetry={history.reload} />}
      {history.data?.map((m) => <MessageView key={m.id} m={m} />)}
      <form className="comment" onSubmit={onSubmit}>
        <div className="comment-head"><span className="strong" style={{ color: "var(--fg)" }}>Ask a follow-up question</span>
          <span className="xs">Answers cite evidence IDs; the conversation stays tied to this incident.</span></div>
        <div className="comment-body stack-sm">
          <textarea className="textarea" value={text} onChange={(e) => setText(e.target.value)} placeholder="e.g. What could explain the latency increase?"
            onKeyDown={(e) => { if (e.key === "Enter" && (e.metaKey || e.ctrlKey)) send(text); }} aria-label="Question" />
          <div className="spread">
            <div className="row-wrap">
              {SUGGESTIONS.map((s) => <button type="button" key={s} className="btn btn-sm" onClick={() => send(s)} disabled={busy}>{s}</button>)}
            </div>
            <button className="btn btn-primary" type="submit" disabled={busy || !text.trim()}><Send size={14} />{busy ? "Asking…" : "Ask"}</button>
          </div>
        </div>
      </form>
    </div>
  );
}
