from __future__ import annotations

from datetime import datetime

from fastapi import APIRouter, Depends, Query, status
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.api.deps import Pagination, resolve_range
from app.database.session import get_db
from app.models import LogRecord, Service, TelemetryRecord, TraceSpan
from app.schemas.api import (
    IngestResponse, LogOut, Page, ServiceDetail, ServiceHealth, SpanOut, TelemetryIngestRequest, TelemetryRecordOut,
)
from app.services import anomaly_service, dashboard_service, incident_service, telemetry_service

router = APIRouter(prefix="/api/telemetry", tags=["telemetry"])


@router.post("/ingest", response_model=IngestResponse, status_code=status.HTTP_201_CREATED)
def ingest(body: TelemetryIngestRequest, detect: bool = Query(False, description="Run detection afterwards"),
           db: Session = Depends(get_db)) -> IngestResponse:
    """Ingest a batch of metrics, logs, spans and deployments. Duplicate metric samples are ignored."""
    payload = {k: [item.model_dump() for item in getattr(body, k)]
               for k in ("metrics", "logs", "spans", "deployments")}
    accepted = telemetry_service.ingest_payload(db, payload)
    result = None
    if detect and body.metrics:
        start = min(m.timestamp for m in body.metrics)
        end = max(m.timestamp for m in body.metrics)
        result = anomaly_service.detect_window(db, start, end)
        result["incidents_created"] = len(incident_service.correlate_window(db, start, end))
    return IngestResponse(accepted=accepted, detect=result)


@router.get("", response_model=Page[TelemetryRecordOut])
def list_telemetry(service: str | None = None, start: datetime | None = None, end: datetime | None = None,
                   minutes: int = Query(60, ge=1, le=10080), page: int = Query(1, ge=1),
                   page_size: int = Query(500, ge=1, le=5000, description="Charts need up to a few thousand rows"),
                   db: Session = Depends(get_db)) -> Page[TelemetryRecordOut]:
    p = Pagination(page, page_size)
    s, e = resolve_range(db, start, end, minutes)
    stmt = select(TelemetryRecord, Service.name).join(Service).where(TelemetryRecord.timestamp >= s,
                                                                     TelemetryRecord.timestamp <= e)
    if service:
        stmt = stmt.where(Service.name == service)
    total = db.scalar(select(func.count()).select_from(stmt.subquery())) or 0
    rows = db.execute(stmt.order_by(TelemetryRecord.timestamp, Service.name)
                      .offset((p.page - 1) * p.page_size).limit(p.page_size)).all()
    items = [TelemetryRecordOut(id=r.id, service=name, timestamp=r.timestamp, cpu_usage=r.cpu_usage,
                                memory_usage=r.memory_usage, latency_ms=r.latency_ms, error_rate=r.error_rate,
                                request_count=r.request_count, db_connections=r.db_connections, source=r.source)
             for r, name in rows]
    return Page(items=items, total=total, page=p.page, page_size=p.page_size)


@router.get("/services", response_model=list[ServiceHealth])
def services(minutes: int = Query(60, ge=5, le=1440), db: Session = Depends(get_db)) -> list[ServiceHealth]:
    return [ServiceHealth(**s) for s in dashboard_service.service_health(db, minutes)]


@router.get("/services/{name}", response_model=ServiceDetail)
def service_detail(name: str, minutes: int = Query(60, ge=5, le=1440), db: Session = Depends(get_db)) -> ServiceDetail:
    telemetry_service.get_service(db, name)  # 404 if unknown
    health = next(s for s in dashboard_service.service_health(db, minutes) if s["name"] == name)
    dependents = sorted(n for n, deps in telemetry_service.dependency_map(db).items() if name in deps)
    return ServiceDetail(**health, dependents=dependents)


@router.get("/logs", response_model=Page[LogOut])
def logs(service: str | None = None, severity: str | None = Query(None, description="e.g. ERROR or WARN,ERROR"),
         q: str | None = None, trace_id: str | None = None, start: datetime | None = None,
         end: datetime | None = None, minutes: int = Query(60, ge=1, le=10080), p: Pagination = Depends(),
         db: Session = Depends(get_db)) -> Page[LogOut]:
    stmt = select(LogRecord, Service.name).join(Service)
    if not trace_id:
        s, e = resolve_range(db, start, end, minutes)
        stmt = stmt.where(LogRecord.timestamp >= s, LogRecord.timestamp <= e)
    else:
        stmt = stmt.where(LogRecord.trace_id == trace_id)
    if service:
        stmt = stmt.where(Service.name == service)
    if severity:
        stmt = stmt.where(LogRecord.severity.in_([x.strip().upper() for x in severity.split(",")]))
    if q:
        stmt = stmt.where(func.lower(LogRecord.message).like(f"%{q.lower()}%"))
    total = db.scalar(select(func.count()).select_from(stmt.subquery())) or 0
    rows = db.execute(stmt.order_by(LogRecord.timestamp.desc(), LogRecord.id.desc())
                      .offset((p.page - 1) * p.page_size).limit(p.page_size)).all()
    return Page(items=[LogOut(id=r.id, service=n, timestamp=r.timestamp, severity=r.severity, message=r.message,
                              trace_id=r.trace_id, span_id=r.span_id) for r, n in rows],
                total=total, page=p.page, page_size=p.page_size)


@router.get("/traces", response_model=Page[SpanOut])
def traces(service: str | None = None, trace_id: str | None = None, status_code: str | None = None,
           start: datetime | None = None, end: datetime | None = None, minutes: int = Query(60, ge=1, le=10080),
           p: Pagination = Depends(), db: Session = Depends(get_db)) -> Page[SpanOut]:
    stmt = select(TraceSpan, Service.name).join(Service)
    if trace_id:
        stmt = stmt.where(TraceSpan.trace_id == trace_id)
    else:
        s, e = resolve_range(db, start, end, minutes)
        stmt = stmt.where(TraceSpan.start_time >= s, TraceSpan.start_time <= e)
    if service:
        stmt = stmt.where(Service.name == service)
    if status_code:
        stmt = stmt.where(TraceSpan.status_code == status_code.upper())
    total = db.scalar(select(func.count()).select_from(stmt.subquery())) or 0
    order = TraceSpan.start_time.asc() if trace_id else TraceSpan.start_time.desc()
    rows = db.execute(stmt.order_by(order).offset((p.page - 1) * p.page_size).limit(p.page_size)).all()
    return Page(items=[SpanOut(id=r.id, trace_id=r.trace_id, span_id=r.span_id, parent_span_id=r.parent_span_id,
                               service=n, operation=r.operation, start_time=r.start_time, duration_ms=r.duration_ms,
                               status_code=r.status_code) for r, n in rows],
                total=total, page=p.page, page_size=p.page_size)
