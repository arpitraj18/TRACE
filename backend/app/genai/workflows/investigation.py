"""The investigation workflow, expressed as a small LangGraph state machine.

    load_context -> retrieve -> prepare_evidence -> generate_report -> validate -> END

Why LangGraph for five sequential steps? It makes the workflow explicit and
inspectable: each node is a plain function that reads the shared `state` dict
and returns the keys it updates. We record each node's duration and outcome in
`trace`, which the UI shows, so you can see exactly what happened. There are no
autonomous agents and no loops: the path is fixed and deterministic.
"""
from __future__ import annotations

import logging
import time
from typing import Any, TypedDict

from langgraph.graph import END, START, StateGraph
from sqlalchemy.orm import Session

from app.core.errors import ExternalServiceError
from app.genai.embeddings.providers import get_embedder
from app.genai.providers.llm import get_llm, llm_status
from app.genai.rag import report as report_mod
from app.genai.rag.evidence import EvidenceBundle, build_evidence
from app.genai.retrieval.hybrid import RetrievedChunk, hybrid_search
from app.models import Incident, InvestigationReport, Service
from app.services import incident_service, root_cause_service

logger = logging.getLogger(__name__)


class InvestigationState(TypedDict, total=False):
    incident_id: int
    incident: Incident
    retrieved: list[RetrievedChunk]
    bundle: EvidenceBundle
    report: dict[str, Any]
    mode: str
    provider: str
    model: str
    validation: dict[str, Any]
    report_id: int
    trace: list[dict[str, Any]]


def _timed(name: str, fn):
    def wrapper(state: InvestigationState) -> dict[str, Any]:
        t0 = time.perf_counter()
        update = fn(state)
        entry = {"node": name, "ms": round((time.perf_counter() - t0) * 1000, 1), "note": update.pop("_note", "")}
        update["trace"] = [*state.get("trace", []), entry]
        return update
    return wrapper


def build_workflow(session: Session):
    def load_context(state: InvestigationState) -> dict[str, Any]:
        inc = incident_service.get_incident(session, state["incident_id"])
        note = f"{inc.number}: {len(inc.services)} services"
        if not inc.predictions:
            inc = root_cause_service.analyze(session, inc.id)
            note += "; root-cause ranking computed"
        return {"incident": inc, "_note": note}

    def retrieve(state: InvestigationState) -> dict[str, Any]:
        inc = state["incident"]
        top = inc.predictions[0].service.name if inc.predictions else None
        from app.genai.rag.evidence import retrieval_query

        query = retrieval_query(inc, top, [])
        runbooks = hybrid_search(session, query, k=4, doc_types=["runbook"])
        history = [r for r in hybrid_search(session, query, k=4, doc_types=["postmortem", "incident"])
                   if r.slug != f"incident-{inc.id}"][:3]
        return {"retrieved": runbooks + history,
                "_note": f"{len(runbooks)} runbook chunks, {len(history)} historical; embeddings: {get_embedder().name}"}

    def prepare_evidence(state: InvestigationState) -> dict[str, Any]:
        bundle, _ = build_evidence(session, state["incident"], retrieved=state["retrieved"])
        return {"bundle": bundle, "_note": f"{len(bundle.items)} evidence items"}

    def generate_report(state: InvestigationState) -> dict[str, Any]:
        inc, bundle = state["incident"], state["bundle"]
        header = (f"{inc.title} ({inc.number}), severity {inc.severity}, from {inc.start_time:%Y-%m-%d %H:%M:%S} "
                  f"to {inc.end_time:%H:%M:%S} UTC. Services: {', '.join(bundle.services)}.")
        llm = get_llm()
        if llm is None:
            return {"report": report_mod.generate_mock(bundle, header), "mode": "mock", "provider": "mock",
                    "model": "template", "_note": "mock template (no LLM configured)"}
        try:
            rep = report_mod.generate_with_llm(llm, bundle, header)
            return {"report": rep, "mode": "llm", "provider": llm.provider, "model": llm.model,
                    "_note": f"{llm.provider}/{llm.model}"}
        except (ExternalServiceError, ValueError) as exc:
            logger.warning("LLM report failed, falling back to template: %s", exc)
            rep = report_mod.generate_mock(bundle, header)
            rep["notice"] = (f"The LLM call failed ({str(exc)[:200]}). Showing the deterministic template "
                             "report instead. " + report_mod.MOCK_NOTICE)
            return {"report": rep, "mode": "mock", "provider": "mock", "model": "template (fallback)",
                    "_note": "LLM failed; template fallback"}

    def validate(state: InvestigationState) -> dict[str, Any]:
        known = {s.name for s in session.query(Service).all()}
        result = report_mod.validate(state["report"], state["bundle"], known)
        rec = InvestigationReport(
            incident_id=state["incident"].id, mode=state["mode"], provider=state["provider"], model=state["model"],
            report=state["report"], evidence=state["bundle"].as_dicts(), validation=result,
            workflow_trace=[*state.get("trace", []), {"node": "validate", "ms": 0,
                                                       "note": "passed" if result["passed"] else "issues found"}],
        )
        session.add(rec)
        session.flush()
        return {"validation": result, "report_id": rec.id,
                "_note": f"{'passed' if result['passed'] else 'issues found'}; {len(result['warnings'])} warning(s)"}

    g = StateGraph(InvestigationState)
    for name, fn in [("load_context", load_context), ("retrieve", retrieve), ("prepare_evidence", prepare_evidence),
                     ("generate_report", generate_report), ("validate", validate)]:
        g.add_node(name, _timed(name, fn))
    g.add_edge(START, "load_context")
    g.add_edge("load_context", "retrieve")
    g.add_edge("retrieve", "prepare_evidence")
    g.add_edge("prepare_evidence", "generate_report")
    g.add_edge("generate_report", "validate")
    g.add_edge("validate", END)
    return g.compile()


def run_investigation(session: Session, incident_id: int) -> InvestigationReport:
    workflow = build_workflow(session)
    final = workflow.invoke({"incident_id": incident_id, "trace": []})
    rec = session.get(InvestigationReport, final["report_id"])
    rec.workflow_trace = final["trace"]  # includes the validate node's timing
    session.flush()
    return rec


WORKFLOW_NODES = ["load_context", "retrieve", "prepare_evidence", "generate_report", "validate"]


def workflow_description() -> dict[str, Any]:
    return {"nodes": WORKFLOW_NODES, "llm": llm_status()}
