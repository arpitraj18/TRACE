"""Incidents: create them from anomalies, query them, and assemble the detail view."""
from __future__ import annotations

from datetime import datetime, timedelta
from typing import Any

import pandas as pd
from sqlalchemy import func, or_, select
from sqlalchemy.orm import Session, joinedload, selectinload

from app.core.config import get_settings
from app.core.errors import NotFoundError, TraceError
from app.core.timeutils import utcnow
from app.ml.correlation import SYMPTOMS, correlate, enrich_anomalies
from app.models import (
    Anomaly, Deployment, Incident, IncidentService, InvestigationReport, LogRecord, RootCausePrediction,
    Service, SimulationRun, TraceSpan,
)
from app.services.telemetry_service import dependency_map, load_frames, service_ids

SEVERITY_ORDER = {"critical": 0, "high": 1, "medium": 2, "low": 3}
VALID_STATUSES = {"open", "investigating", "resolved"}


def correlate_window(session: Session, start: datetime, end: datetime, method: str | None = None) -> list[Incident]:
    """Group unassigned anomalies of `method` in [start, end] into new incidents."""
    s = get_settings()
    method = method or s.detection_method
    rows = session.execute(
        select(Anomaly.id, Service.name, Anomaly.timestamp, Anomaly.score, Anomaly.top_metric, Anomaly.metric_values)
        .join(Service, Anomaly.service_id == Service.id)
        .where(Anomaly.method == method, Anomaly.incident_id.is_(None),
               Anomaly.timestamp >= start, Anomaly.timestamp <= end)
    ).all()
    if not rows:
        return []
    anomalies = pd.DataFrame(
        [{"anomaly_id": r[0], "service": r[1], "timestamp": pd.Timestamp(r[2]), "score": r[3],
          "top_metric": r[4], "error_rate": float((r[5] or {}).get("error_rate", 0.0))} for r in rows]
    )
    _, logs, spans, _ = load_frames(session, start, end + timedelta(seconds=s.step_seconds))
    enriched = enrich_anomalies(anomalies, logs, spans, s.step_seconds)
    candidates = correlate(enriched, dependency_map(session), max_gap_seconds=4 * s.step_seconds)
    ids = service_ids(session)
    created: list[Incident] = []
    for cand in candidates:
        incident = Incident(
            title=cand.title, summary=cand.summary, start_time=cand.start_time, end_time=cand.end_time,
            severity=cand.severity, status="open", detection_method=method,
        )
        session.add(incident)
        session.flush()
        for sm in cand.services:
            session.add(IncidentService(
                incident_id=incident.id, service_id=ids[sm.service], first_anomaly_at=sm.first_anomaly_at,
                anomaly_count=sm.anomaly_count, max_score=sm.max_score, top_metric=sm.top_metric,
            ))
        for a in session.scalars(select(Anomaly).where(Anomaly.id.in_(cand.anomaly_ids))):
            a.incident_id = incident.id
        created.append(incident)
    session.flush()
    return created


def list_incidents(
    session: Session, status: str | None = None, severity: str | None = None, service: str | None = None,
    q: str | None = None, sort: str = "newest", page: int = 1, page_size: int = 25,
) -> tuple[list[Incident], int]:
    stmt = select(Incident)
    if status == "closed":
        stmt = stmt.where(Incident.status == "resolved")
    elif status == "open":
        stmt = stmt.where(Incident.status.in_(["open", "investigating"]))
    elif status:
        stmt = stmt.where(Incident.status == status)
    if severity:
        stmt = stmt.where(Incident.severity == severity)
    if service:
        stmt = stmt.where(Incident.id.in_(
            select(IncidentService.incident_id).join(Service, IncidentService.service_id == Service.id)
            .where(Service.name == service)))
    if q:
        like = f"%{q.lower()}%"
        conds = [func.lower(Incident.title).like(like), func.lower(Incident.summary).like(like)]
        digits = q.upper().replace("INC-", "").strip()
        if digits.isdigit():
            conds.append(Incident.id == int(digits))
        stmt = stmt.where(or_(*conds))
    total = session.scalar(select(func.count()).select_from(stmt.subquery())) or 0
    order = {
        "newest": [Incident.start_time.desc()],
        "oldest": [Incident.start_time.asc()],
        "severity": [Incident.severity.asc(), Incident.start_time.desc()],  # re-sorted below
    }.get(sort, [Incident.start_time.desc()])
    stmt = stmt.options(
        selectinload(Incident.services).joinedload(IncidentService.service),
        selectinload(Incident.predictions).joinedload(RootCausePrediction.service),
    ).order_by(*order)
    if sort == "severity":
        items = sorted(session.scalars(stmt).all(), key=lambda i: (SEVERITY_ORDER.get(i.severity, 9),
                                                                  -i.start_time.timestamp()))
        return items[(page - 1) * page_size: page * page_size], int(total)
    items = session.scalars(stmt.offset((page - 1) * page_size).limit(page_size)).all()
    return list(items), int(total)


def get_incident(session: Session, incident_id: int) -> Incident:
    inc = session.get(
        Incident, incident_id,
        options=[selectinload(Incident.services).joinedload(IncidentService.service),
                 selectinload(Incident.predictions).joinedload(RootCausePrediction.service)],
    )
    if inc is None:
        raise NotFoundError(f"Incident {incident_id} not found")
    return inc


def update_status(session: Session, incident_id: int, status: str) -> Incident:
    if status not in VALID_STATUSES:
        raise TraceError(f"status must be one of {sorted(VALID_STATUSES)}")
    inc = get_incident(session, incident_id)
    inc.status = status
    inc.resolved_at = utcnow() if status == "resolved" else None
    session.flush()
    if status == "resolved":
        # Resolved incidents become searchable "historical incidents" for the RAG assistant.
        from app.genai.rag.knowledge import index_resolved_incident

        index_resolved_incident(session, inc)
    return inc


def latest_report(session: Session, incident_id: int) -> InvestigationReport | None:
    return session.scalar(
        select(InvestigationReport).where(InvestigationReport.incident_id == incident_id)
        .order_by(InvestigationReport.id.desc()).limit(1)
    )


def evidence(session: Session, inc: Incident, log_limit: int = 25) -> dict[str, Any]:
    """Observed facts for an incident: logs, error traces, deployments and dependency edges."""
    step = timedelta(seconds=get_settings().step_seconds)
    start, end = inc.start_time - 2 * step, inc.end_time + 2 * step
    svc_ids = [s.service_id for s in inc.services]
    names = [s.service.name for s in inc.services]
    logs = session.execute(
        select(LogRecord, Service.name).join(Service, LogRecord.service_id == Service.id)
        .where(LogRecord.service_id.in_(svc_ids), LogRecord.timestamp >= start, LogRecord.timestamp <= end,
               LogRecord.severity.in_(["WARN", "ERROR", "CRITICAL"]))
        .order_by(LogRecord.timestamp).limit(500)
    ).all()
    # Keep a representative sample: the most frequent messages first, earliest occurrence of each.
    seen: dict[str, dict] = {}
    for rec, svc in logs:
        key = f"{svc}|{rec.message[:60]}"
        if key not in seen:
            seen[key] = {"id": rec.id, "timestamp": rec.timestamp, "service": svc, "severity": rec.severity,
                         "message": rec.message, "trace_id": rec.trace_id, "count": 0}
        seen[key]["count"] += 1
    sev_rank = {"CRITICAL": 0, "ERROR": 1, "WARN": 2}
    sample_logs = sorted(seen.values(), key=lambda x: (sev_rank.get(x["severity"], 3), -x["count"]))[:log_limit]
    sample_logs.sort(key=lambda x: x["timestamp"])
    traces = session.execute(
        select(TraceSpan.trace_id, func.count().label("error_spans"), func.min(TraceSpan.start_time))
        .where(TraceSpan.service_id.in_(svc_ids), TraceSpan.start_time >= start, TraceSpan.start_time <= end,
               TraceSpan.status_code == "ERROR")
        .group_by(TraceSpan.trace_id).order_by(func.count().desc()).limit(8)
    ).all()
    trace_rows = []
    for trace_id, count, first in traces:
        spans = session.execute(
            select(Service.name, TraceSpan.operation, TraceSpan.duration_ms, TraceSpan.status_code)
            .join(Service, TraceSpan.service_id == Service.id).where(TraceSpan.trace_id == trace_id)
        ).all()
        trace_rows.append({"trace_id": trace_id, "error_spans": int(count), "start_time": first,
                           "services": sorted({s[0] for s in spans}),
                           "failing_services": sorted({s[0] for s in spans if s[3] == "ERROR"})})
    deploys = session.execute(
        select(Deployment, Service.name).join(Service, Deployment.service_id == Service.id)
        .where(Deployment.timestamp >= inc.start_time - timedelta(minutes=30), Deployment.timestamp <= end)
        .order_by(Deployment.timestamp)
    ).all()
    deps = dependency_map(session)
    edges = [{"caller": c, "callee": d} for c, ds in deps.items() for d in ds]
    return {
        "logs": sample_logs,
        "traces": trace_rows,
        "deployments": [{"service": n, "timestamp": d.timestamp, "version": d.version,
                         "description": d.description} for d, n in deploys],
        "dependencies": edges,
        "involved_services": names,
    }


def timeline(session: Session, inc: Incident) -> list[dict[str, Any]]:
    """Chronological events for the incident detail page (all derived from stored records)."""
    events: list[dict[str, Any]] = []
    services = sorted(inc.services, key=lambda s: s.first_anomaly_at)
    if services:
        first = services[0]
        events.append({"timestamp": first.first_anomaly_at, "kind": "detected",
                       "title": f"First anomaly on {first.service.name}",
                       "detail": f"{SYMPTOMS.get(first.top_metric, first.top_metric)} "
                                 f"(score {first.max_score:.3f}, {inc.detection_method})"})
    for s in services[1:]:
        events.append({"timestamp": s.first_anomaly_at, "kind": "service_affected",
                       "title": f"{s.service.name} became anomalous",
                       "detail": f"{s.anomaly_count} anomalous samples; top metric {s.top_metric}"})
    events.append({"timestamp": inc.created_at, "kind": "incident_created",
                   "title": f"Incident {inc.number} opened",
                   "detail": f"{len(services)} services correlated; severity {inc.severity}"})
    for d in session.execute(
        select(Deployment, Service.name).join(Service, Deployment.service_id == Service.id)
        .where(Deployment.timestamp >= inc.start_time - timedelta(minutes=15), Deployment.timestamp <= inc.end_time)
    ).all():
        events.append({"timestamp": d[0].timestamp, "kind": "deployment",
                       "title": f"Deployment {d[0].version} to {d[1]}", "detail": d[0].description})
    if inc.predictions:
        top = inc.predictions[0]
        events.append({"timestamp": top.created_at, "kind": "rca",
                       "title": "Root cause analysis completed",
                       "detail": f"{top.model_name}: {top.service.name} ranked first (score {top.score:.3f})"})
    for rep in session.scalars(select(InvestigationReport).where(InvestigationReport.incident_id == inc.id)):
        events.append({"timestamp": rep.created_at, "kind": "investigation",
                       "title": "AI investigation report generated",
                       "detail": f"{'Mock template' if rep.mode == 'mock' else rep.provider + ' / ' + rep.model}"})
    if inc.resolved_at:
        events.append({"timestamp": inc.resolved_at, "kind": "resolved", "title": "Incident resolved", "detail": ""})
    events.sort(key=lambda e: e["timestamp"])
    return events


def simulation_ground_truth(session: Session, inc: Incident) -> dict[str, Any] | None:
    if not inc.simulation_run_id:
        return None
    run = session.get(SimulationRun, inc.simulation_run_id)
    if not run:
        return None
    return {"simulation_run_id": run.id, "fault_type": run.fault_type, "target_service": run.target_service,
            "intensity": run.intensity, "fault_start": run.fault_start, "fault_end": run.fault_end}


def related_anomalies(session: Session, incident_id: int, limit: int = 200) -> list[Anomaly]:
    return list(session.scalars(
        select(Anomaly).options(joinedload(Anomaly.service)).where(Anomaly.incident_id == incident_id)
        .order_by(Anomaly.timestamp).limit(limit)
    ))
