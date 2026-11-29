"""Smaller route groups: jobs, simulations, dashboard, knowledge base, evaluation, system."""
from __future__ import annotations

import json

from fastapi import APIRouter, Depends, Query
from sqlalchemy import func, select, text
from sqlalchemy.orm import Session

from app import __version__
from app.core.config import get_settings
from app.core.errors import NotFoundError
from app.database.session import get_db, is_postgres
from app.genai.embeddings.providers import embedding_status, get_embedder
from app.genai.providers.llm import llm_status
from app.genai.rag.knowledge import ingest_directory
from app.genai.retrieval.hybrid import hybrid_search
from app.models import DocumentChunk, Runbook, SimulationRun
from app.schemas.api import (
    ActivityEvent, DashboardSummary, FaultTypeOut, JobOut, RunbookDetail, RunbookOut, SearchHit, SearchRequest,
    SearchResponse, ServiceHealth, SimulationRunOut, SystemMetrics, SystemStatus,
)
from app.services import dashboard_service, jobs, ml_registry
from app.services.telemetry_service import latest_timestamp
from app.telemetry.simulator import FAULT_TYPES

jobs_router = APIRouter(prefix="/api/jobs", tags=["jobs"])
sim_router = APIRouter(prefix="/api/simulations", tags=["simulations"])
dash_router = APIRouter(prefix="/api/dashboard", tags=["dashboard"])
kb_router = APIRouter(prefix="/api/runbooks", tags=["knowledge base"])
system_router = APIRouter(prefix="/api", tags=["system"])


@jobs_router.get("", response_model=list[JobOut])
def list_jobs(limit: int = Query(20, ge=1, le=100)) -> list[JobOut]:
    return [JobOut(**j) for j in jobs.recent_jobs(limit)]


@jobs_router.get("/{job_id}", response_model=JobOut)
def get_job(job_id: str) -> JobOut:
    return JobOut(**jobs.get_job(job_id))


@sim_router.get("", response_model=list[SimulationRunOut])
def list_runs(limit: int = Query(20, ge=1, le=200), db: Session = Depends(get_db)) -> list[SimulationRunOut]:
    runs = db.scalars(select(SimulationRun).order_by(SimulationRun.id.desc()).limit(limit))
    return [SimulationRunOut.model_validate(r) for r in runs]


@sim_router.get("/fault-types", response_model=list[FaultTypeOut])
def fault_types() -> list[FaultTypeOut]:
    return [FaultTypeOut(key=f.key, label=f.label, description=f.description, primary_metrics=list(f.primary_metrics))
            for f in FAULT_TYPES.values()]


@dash_router.get("/summary", response_model=DashboardSummary)
def summary(db: Session = Depends(get_db)) -> DashboardSummary:
    return DashboardSummary(**dashboard_service.summary(db))


@dash_router.get("/metrics", response_model=SystemMetrics)
def metrics(minutes: int = Query(60, ge=5, le=1440), service: str | None = None,
            db: Session = Depends(get_db)) -> SystemMetrics:
    return SystemMetrics(**dashboard_service.system_metrics(db, minutes, service))


@dash_router.get("/service-health", response_model=list[ServiceHealth])
def service_health(minutes: int = Query(60, ge=5, le=1440), db: Session = Depends(get_db)) -> list[ServiceHealth]:
    return [ServiceHealth(**s) for s in dashboard_service.service_health(db, minutes)]


@dash_router.get("/activity", response_model=list[ActivityEvent])
def activity(limit: int = Query(30, ge=1, le=100), db: Session = Depends(get_db)) -> list[ActivityEvent]:
    return [ActivityEvent(**e) for e in dashboard_service.activity(db, limit)]


def _runbook_out(r: Runbook, chunks: int) -> RunbookOut:
    return RunbookOut(id=r.id, slug=r.slug, title=r.title, doc_type=r.doc_type, services=r.services,
                      source_path=r.source_path, chunk_count=chunks, embedding_provider=r.embedding_provider,
                      updated_at=r.updated_at)


@kb_router.get("", response_model=list[RunbookOut])
def list_runbooks(doc_type: str | None = None, db: Session = Depends(get_db)) -> list[RunbookOut]:
    counts = dict(db.execute(select(DocumentChunk.runbook_id, func.count()).group_by(DocumentChunk.runbook_id)).all())
    stmt = select(Runbook).order_by(Runbook.doc_type, Runbook.title)
    if doc_type:
        stmt = stmt.where(Runbook.doc_type == doc_type)
    return [_runbook_out(r, counts.get(r.id, 0)) for r in db.scalars(stmt)]


@kb_router.post("/reindex")
def reindex(force: bool = False, db: Session = Depends(get_db)) -> dict:
    """Re-read data/runbooks and re-embed changed documents (force=true re-embeds everything)."""
    return ingest_directory(db, force=force)


@kb_router.post("/search", response_model=SearchResponse)
def search(body: SearchRequest, db: Session = Depends(get_db)) -> SearchResponse:
    """Debug view of hybrid retrieval: see vector rank, keyword rank and fused score for each hit."""
    hits = hybrid_search(db, body.query, k=body.k, doc_types=body.doc_types)
    emb = get_embedder()
    return SearchResponse(query=body.query, embedding_provider=emb.name, embeddings_are_mock=emb.is_mock,
                          hits=[SearchHit(chunk_id=h.chunk_id, ref=h.chunk_ref, slug=h.slug, title=h.title,
                                          doc_type=h.doc_type, heading=h.heading, content=h.content,
                                          vector_rank=h.vector_rank, keyword_rank=h.keyword_rank,
                                          vector_score=h.vector_score, keyword_score=h.keyword_score,
                                          rrf_score=round(h.rrf_score, 6)) for h in hits])


@kb_router.get("/{slug}", response_model=RunbookDetail)
def get_runbook(slug: str, db: Session = Depends(get_db)) -> RunbookDetail:
    r = db.scalar(select(Runbook).where(Runbook.slug == slug))
    if r is None:
        raise NotFoundError(f"Document '{slug}' not found")
    return RunbookDetail(**_runbook_out(r, len(r.chunks)).model_dump(), content=r.content)


@system_router.get("/evaluation")
def evaluation() -> dict:
    """Experimental results written by `python ml/evaluate.py` (never hard-coded)."""
    path = get_settings().evaluation_results_path
    if not path.exists():
        raise NotFoundError("No evaluation results found. Run `python ml/evaluate.py`.")
    return json.loads(path.read_text())


@system_router.get("/health")
def health(db: Session = Depends(get_db)) -> dict:
    db.execute(text("SELECT 1"))
    return {"status": "ok"}


@system_router.get("/system/status", response_model=SystemStatus)
def system_status(db: Session = Depends(get_db)) -> SystemStatus:
    s = get_settings()
    redis_info: dict = {"configured": s.job_backend == "redis", "reachable": None}
    if s.job_backend == "redis":
        try:
            import redis

            redis_info["reachable"] = bool(redis.Redis.from_url(s.redis_url, socket_timeout=1).ping())
        except Exception as exc:
            redis_info.update(reachable=False, error=str(exc)[:120])
    pgvector = None
    if is_postgres(db):
        pgvector = db.scalar(text("SELECT extversion FROM pg_extension WHERE extname = 'vector'"))
    return SystemStatus(
        app=s.app_name, environment=s.environment, version=__version__,
        database={"dialect": db.get_bind().dialect.name, "pgvector": pgvector},
        redis=redis_info, job_backend=s.job_backend, detection_method=s.detection_method,
        models=ml_registry.status(), llm=llm_status(), embeddings=embedding_status(),
        knowledge_base={"documents": db.scalar(select(func.count(Runbook.id))) or 0,
                        "chunks": db.scalar(select(func.count(DocumentChunk.id))) or 0},
        data_through=latest_timestamp(db),
    )
