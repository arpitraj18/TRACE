from __future__ import annotations

from fastapi import APIRouter, Depends, Query, status
from sqlalchemy.orm import Session

from app.api import serializers
from app.core.errors import NotFoundError, TraceError
from app.database.session import get_db
from app.genai.rag import chat as chat_mod
from app.genai.workflows.investigation import run_investigation
from app.ml.root_cause.features import FEATURE_DESCRIPTIONS
from app.schemas.api import (
    ChatRequest, ChatResponse, IncidentDetail, IncidentListItem, IncidentStatusUpdate, InvestigationReportOut,
    JobOut, MessageOut, Page, RootCauseResponse, SimulationRequest,
)
from app.services import incident_service, jobs, root_cause_service, telemetry_service

router = APIRouter(prefix="/api/incidents", tags=["incidents"])


@router.get("", response_model=Page[IncidentListItem])
def list_incidents(status_filter: str | None = Query(None, alias="status",
                                                     pattern="^(open|closed|investigating|resolved)$"),
                   severity: str | None = Query(None, pattern="^(critical|high|medium|low)$"),
                   service: str | None = None, q: str | None = None,
                   sort: str = Query("newest", pattern="^(newest|oldest|severity)$"),
                   page: int = Query(1, ge=1), page_size: int = Query(25, ge=1, le=200),
                   db: Session = Depends(get_db)) -> Page[IncidentListItem]:
    items, total = incident_service.list_incidents(db, status_filter, severity, service, q, sort, page, page_size)
    return Page(items=[serializers.incident_item(i) for i in items], total=total, page=page, page_size=page_size)


@router.post("/simulate", response_model=JobOut, status_code=status.HTTP_202_ACCEPTED)
def simulate(body: SimulationRequest, db: Session = Depends(get_db)) -> JobOut:
    """Start a fault simulation job. Poll GET /api/jobs/{id} for progress."""
    if body.fault_type != "none":
        if not body.service:
            raise TraceError("service is required when fault_type is not 'none'")
        telemetry_service.get_service(db, body.service)
    telemetry_service.ensure_services(db)
    return JobOut(**jobs.submit("simulation", body.model_dump()))


@router.get("/{incident_id}", response_model=IncidentDetail)
def get_incident(incident_id: int, db: Session = Depends(get_db)) -> IncidentDetail:
    return serializers.incident_detail(db, incident_service.get_incident(db, incident_id))


@router.patch("/{incident_id}", response_model=IncidentDetail)
def update_incident(incident_id: int, body: IncidentStatusUpdate, db: Session = Depends(get_db)) -> IncidentDetail:
    inc = incident_service.update_status(db, incident_id, body.status)
    return serializers.incident_detail(db, inc)


@router.post("/{incident_id}/analyze", response_model=RootCauseResponse)
def analyze(incident_id: int, db: Session = Depends(get_db)) -> RootCauseResponse:
    """(Re)run root-cause ranking for an incident."""
    root_cause_service.analyze(db, incident_id)
    return root_cause(incident_id, db)


@router.get("/{incident_id}/root-cause", response_model=RootCauseResponse)
def root_cause(incident_id: int, db: Session = Depends(get_db)) -> RootCauseResponse:
    inc = incident_service.get_incident(db, incident_id)
    preds = sorted(inc.predictions, key=lambda p: p.rank)
    model = preds[0].model_name if preds else None
    note = ("No ranking yet: POST /api/incidents/{id}/analyze." if not preds else
            "Ranking scores order the candidates; they are not calibrated probabilities."
            if not model.startswith("heuristic") else
            "Heuristic fallback (no trained model found): candidates ordered by earliest anomaly.")
    return RootCauseResponse(incident_id=inc.id, model_name=model, note=note,
                             predictions=[serializers.prediction(p) for p in preds],
                             feature_descriptions=FEATURE_DESCRIPTIONS)


@router.post("/{incident_id}/investigate", response_model=InvestigationReportOut)
def investigate(incident_id: int, db: Session = Depends(get_db)) -> InvestigationReportOut:
    """Run the LangGraph RAG workflow and store a structured, validated investigation report."""
    return serializers.report(run_investigation(db, incident_id))


@router.get("/{incident_id}/investigation", response_model=InvestigationReportOut)
def latest_investigation(incident_id: int, db: Session = Depends(get_db)) -> InvestigationReportOut:
    incident_service.get_incident(db, incident_id)
    rep = incident_service.latest_report(db, incident_id)
    if rep is None:
        raise NotFoundError("No investigation report yet: POST /api/incidents/{id}/investigate")
    return serializers.report(rep)


@router.post("/{incident_id}/chat", response_model=ChatResponse)
def chat(incident_id: int, body: ChatRequest, db: Session = Depends(get_db)) -> ChatResponse:
    q, a, _ = chat_mod.ask(db, incident_id, body.message)
    return ChatResponse(incident_id=incident_id, question=MessageOut.model_validate(q),
                        answer=MessageOut.model_validate(a), mode=a.mode)


@router.get("/{incident_id}/chat", response_model=list[MessageOut])
def chat_history(incident_id: int, db: Session = Depends(get_db)) -> list[MessageOut]:
    incident_service.get_incident(db, incident_id)
    return [MessageOut.model_validate(m) for m in chat_mod.conversation_messages(db, incident_id)]
