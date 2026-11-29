"""Follow-up questions about one incident, answered from evidence with citations."""
from __future__ import annotations

import re
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.errors import ExternalServiceError, TraceError
from app.genai.providers.llm import get_llm
from app.genai.rag.evidence import EvidenceBundle, EvidenceItem, build_evidence
from app.genai.retrieval.hybrid import hybrid_search
from app.models import Conversation, Message
from app.services import incident_service, root_cause_service

REF_RE = re.compile(r"\[([ELTGPDH]\d+)\]")
MOCK_PREFIX = "Mock response (template-based, no LLM was called)."

CHAT_SYSTEM = """You are TRACE's incident investigation assistant. Answer the engineer's question about ONE incident.
Use only the numbered evidence. Cite evidence inline like [E2] or [P1] after each claim.
Clearly separate what was observed (E, L, T, G), what the ML models predicted (P), and your own hypotheses
(say "this may" / "a possible explanation"). Ranking scores are not probabilities. If the evidence cannot answer
the question, say so plainly and suggest what data would help. Never invent logs, metrics or past incidents.
Keep answers under 200 words. Use short paragraphs or a short list."""


def _conversation(session: Session, incident_id: int) -> Conversation:
    conv = session.scalar(select(Conversation).where(Conversation.incident_id == incident_id)
                          .order_by(Conversation.id.desc()).limit(1))
    if conv is None:
        conv = Conversation(incident_id=incident_id)
        session.add(conv)
        session.flush()
    return conv


def _cite(items: list[EvidenceItem]) -> str:
    return " ".join(f"[{i.id}]" for i in items)


def mock_answer(question: str, b: EvidenceBundle) -> str:
    q = question.lower()
    P = [p for p in b.by_prefix("P") if p.data.get("rank")]
    E, L, T, D, H = (b.by_prefix(x) for x in "ELTDH")
    top = P[0] if P else None
    lines: list[str] = []
    if any(w in q for w in ("why", "rank", "first", "model")) and top:
        lines.append(f"The root-cause model ranked {top.data['service']} first with ranking score "
                     f"{top.data['score']:.3f} [{top.id}]. This is a model prediction, not a confirmed cause.")
        for f, c in sorted(top.data["contributions"].items(), key=lambda kv: -kv[1])[:3]:
            lines.append(f"- {f} = {top.data['features'].get(f, 0):.2f} pushed the score up by {c:+.2f} [{top.id}]")
    elif any(w in q for w in ("similar", "before", "history", "previous", "happened")):
        if H:
            lines.append("Retrieved historical records that may be related:")
            lines += [f"- {h.data['title']} ({h.data['heading'] or 'overview'}) [{h.id}]" for h in H]
        else:
            lines.append("No similar historical incidents were retrieved from the knowledge base.")
    elif any(w in q for w in ("affected", "which services", "impact", "blast")):
        lines.append(f"Services correlated into this incident: {', '.join(b.services)}.")
        lines += [f"- {e.text} [{e.id}]" for e in E[:4]]
    elif any(w in q for w in ("next", "investigate", "should", "fix", "do", "steps", "runbook")):
        if top:
            lines.append(f"Start with the top-ranked candidate, {top.data['service']} [{top.id}], and verify it "
                         "against its own logs and metrics.")
        lines += [f"- Follow \"{d.data['heading'] or d.data['title']}\" in {d.data['title']} [{d.id}]" for d in D[:3]]
    elif any(w in q for w in ("latency", "slow", "cause", "explain", "error")):
        lines.append("Observed facts that bear on this question:")
        lines += [f"- {e.text} [{e.id}]" for e in E[:3]]
        lines += [f"- {log.text} [{log.id}]" for log in L[:2]]
        if top:
            lines.append(f"The model's leading candidate is {top.data['service']} [{top.id}]; a template cannot "
                         "interpret causality beyond this. Configure an LLM for an explanatory answer.")
    else:
        lines.append("Evidence most relevant to your question:")
        lines += [f"- {i.text[:220]} [{i.id}]" for i in (E[:2] + L[:2] + P[:1] + D[:1])]
    if not lines:
        lines.append("The available evidence does not answer this question.")
    return MOCK_PREFIX + "\n\n" + "\n".join(lines)


def ask(session: Session, incident_id: int, question: str) -> tuple[Message, Message, EvidenceBundle]:
    question = question.strip()
    if not question:
        raise TraceError("Question must not be empty")
    if len(question) > 2000:
        raise TraceError("Question is too long (max 2000 characters)")
    inc = incident_service.get_incident(session, incident_id)
    if not inc.predictions:
        inc = root_cause_service.analyze(session, inc.id)
    top = inc.predictions[0].service.name if inc.predictions else ""
    query = f"{question} {inc.title} {top}"
    retrieved = hybrid_search(session, query, k=4, doc_types=["runbook"]) + \
        [r for r in hybrid_search(session, query, k=3, doc_types=["postmortem", "incident"])
         if r.slug != f"incident-{inc.id}"]
    bundle, _ = build_evidence(session, inc, retrieved=retrieved)
    conv = _conversation(session, inc.id)
    history = [{"role": m.role, "content": m.content} for m in conv.messages[-6:]]
    user_msg = Message(conversation_id=conv.id, role="user", content=question)
    session.add(user_msg)
    session.flush()

    llm = get_llm()
    mode = "mock"
    if llm is not None:
        prompt = (f"Incident {inc.number}: {inc.title}. Services: {', '.join(bundle.services)}.\n\n"
                  f"EVIDENCE:\n{bundle.to_prompt()}\n\nQUESTION: {question}")
        try:
            answer = llm.complete(CHAT_SYSTEM, [*history, {"role": "user", "content": prompt}], max_tokens=None)
            mode = "llm"
        except ExternalServiceError as exc:
            answer = f"The LLM call failed ({str(exc)[:160]}). " + mock_answer(question, bundle)
    else:
        answer = mock_answer(question, bundle)

    ids = bundle.ids()
    cited = REF_RE.findall(answer)
    unknown = sorted({c for c in cited if c not in ids})
    for u in unknown:  # make invalid citations visible instead of silently trusting them
        answer = answer.replace(f"[{u}]", f"[{u}: unknown reference removed]")
    by_id = {i.id: i for i in bundle.items}
    refs: list[dict[str, Any]] = [
        {"id": c, "kind": by_id[c].kind, "source": by_id[c].source, "text": by_id[c].text[:400],
         "title": by_id[c].data.get("title")}
        for c in dict.fromkeys(cited) if c in ids
    ]
    assistant = Message(conversation_id=conv.id, role="assistant", content=answer, mode=mode,
                        evidence_refs=refs, grounded=bool(refs) and not unknown)
    session.add(assistant)
    session.flush()
    return user_msg, assistant, bundle


def conversation_messages(session: Session, incident_id: int) -> list[Message]:
    conv = session.scalar(select(Conversation).where(Conversation.incident_id == incident_id)
                          .order_by(Conversation.id.desc()).limit(1))
    return list(conv.messages) if conv else []
