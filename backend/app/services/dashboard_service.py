"""Aggregations for the Overview page. Time ranges are anchored at the latest telemetry
sample (the "data clock"), so seeded demo data stays visible even days later."""
from __future__ import annotations

from datetime import timedelta
from typing import Any

import numpy as np
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.core.config import get_settings
from app.models import (
    Anomaly, Deployment, Incident, IncidentService, InvestigationReport, LogRecord, RootCausePrediction, Service,
    SimulationRun,
)
from app.services.telemetry_service import latest_timestamp, load_frames, window_bounds

ACTIVE_ANOMALY_WINDOW = timedelta(minutes=10)


def service_health(session: Session, minutes: int = 60) -> list[dict[str, Any]]:
    s = get_settings()
    start, end = window_bounds(session, minutes)
    metrics, *_ = load_frames(session, start, end, include_logs=False, include_spans=False)
    active_since = end - ACTIVE_ANOMALY_WINDOW
    active = dict(session.execute(
        select(Service.name, func.count(Anomaly.id)).join(Anomaly, Anomaly.service_id == Service.id)
        .where(Anomaly.method == s.detection_method, Anomaly.timestamp >= active_since)
        .group_by(Service.name)).all())
    open_incidents = dict(session.execute(
        select(Service.name, func.count(Incident.id))
        .join(IncidentService, IncidentService.service_id == Service.id)
        .join(Incident, Incident.id == IncidentService.incident_id)
        .where(Incident.status != "resolved").group_by(Service.name)).all())
    last_log = dict(session.execute(
        select(Service.name, func.max(LogRecord.timestamp)).join(LogRecord, LogRecord.service_id == Service.id)
        .group_by(Service.name)).all())
    out = []
    for svc in session.scalars(select(Service).order_by(Service.name)):
        d = metrics[metrics["service"] == svc.name] if not metrics.empty else metrics
        row: dict[str, Any] = {
            "name": svc.name, "display_name": svc.display_name, "description": svc.description, "tier": svc.tier,
            "dependencies": svc.dependencies, "active_anomalies": int(active.get(svc.name, 0)),
            "open_incidents": int(open_incidents.get(svc.name, 0)), "last_activity": last_log.get(svc.name),
        }
        if d.empty:
            row.update({"status": "no_data", "error_rate": None, "p95_latency_ms": None, "cpu_usage": None,
                        "memory_usage": None, "request_rate": None, "last_sample": None})
        else:
            recent = d[d["timestamp"] >= end - timedelta(minutes=5)]
            latest = d.iloc[-1]
            err = float(recent["error_rate"].mean()) if not recent.empty else float(latest["error_rate"])
            row.update({
                "error_rate": round(err, 3),
                "p95_latency_ms": round(float(np.percentile(d["latency_ms"], 95)), 1),
                "cpu_usage": round(float(latest["cpu_usage"]), 1),
                "memory_usage": round(float(latest["memory_usage"]), 1),
                "request_rate": round(float(latest["request_count"]) / s.step_seconds, 2),
                "last_sample": latest["timestamp"].to_pydatetime(),
            })
            n = row["active_anomalies"]
            row["status"] = "critical" if n >= 4 or err >= 10 else "degraded" if n >= 1 else "healthy"
        out.append(row)
    return out


def summary(session: Session) -> dict[str, Any]:
    s = get_settings()
    latest = latest_timestamp(session)
    health = service_health(session, 60)
    open_q = select(Incident).where(Incident.status != "resolved")
    open_list = session.scalars(open_q).all()
    since = (latest or session.scalar(select(func.now()))) - timedelta(hours=24)
    anomalies_24h = session.scalar(select(func.count(Anomaly.id)).where(
        Anomaly.method == s.detection_method, Anomaly.timestamp >= since)) or 0
    statuses = [h["status"] for h in health]
    overall = ("critical" if "critical" in statuses else "degraded" if "degraded" in statuses
               else "no_data" if all(x == "no_data" for x in statuses) else "healthy")
    sev = {k: sum(1 for i in open_list if i.severity == k) for k in ("critical", "high", "medium", "low")}
    return {
        "overall_health": overall,
        "services_monitored": len(health),
        "services_by_status": {k: statuses.count(k) for k in ("healthy", "degraded", "critical", "no_data")},
        "active_incidents": len(open_list),
        "active_incidents_by_severity": sev,
        "anomalies_24h": int(anomalies_24h),
        "detection_method": s.detection_method,
        "data_through": latest,
        "total_incidents": session.scalar(select(func.count(Incident.id))) or 0,
    }


def system_metrics(session: Session, minutes: int = 60, service: str | None = None) -> dict[str, Any]:
    s = get_settings()
    start, end = window_bounds(session, minutes)
    metrics, *_ = load_frames(session, start, end, services=[service] if service else None,
                              include_logs=False, include_spans=False)
    points = []
    if not metrics.empty:
        for ts, g in metrics.groupby("timestamp"):
            req = g["request_count"].sum()
            weights = g["request_count"].clip(lower=1e-9)
            points.append({
                "timestamp": ts.to_pydatetime(),
                "request_rate": round(float(req) / s.step_seconds, 2),
                "error_rate": round(float((g["error_rate"] * weights).sum() / weights.sum()), 3),
                "latency_avg_ms": round(float((g["latency_ms"] * weights).sum() / weights.sum()), 1),
                "latency_max_ms": round(float(g["latency_ms"].max()), 1),
                "cpu_avg": round(float(g["cpu_usage"].mean()), 1),
                "memory_avg": round(float(g["memory_usage"].mean()), 1),
            })
    incidents = session.scalars(select(Incident).where(Incident.end_time >= start, Incident.start_time <= end)).all()
    return {"start": start, "end": end, "step_seconds": s.step_seconds, "service": service, "points": points,
            "incident_windows": [{"id": i.id, "start": i.start_time, "end": i.end_time, "severity": i.severity}
                                 for i in incidents]}


def activity(session: Session, limit: int = 30) -> list[dict[str, Any]]:
    events: list[dict[str, Any]] = []
    for inc in session.scalars(select(Incident).order_by(Incident.created_at.desc()).limit(limit)):
        events.append({"timestamp": inc.start_time, "kind": "incident", "severity": inc.severity,
                       "title": f"{inc.number} opened: {inc.title}", "incident_id": inc.id})
        if inc.resolved_at:
            events.append({"timestamp": inc.resolved_at, "kind": "resolved", "severity": None,
                           "title": f"{inc.number} resolved", "incident_id": inc.id})
    for run in session.scalars(select(SimulationRun).order_by(SimulationRun.id.desc()).limit(limit)):
        label = "normal traffic" if run.fault_type == "none" else f"{run.fault_type} on {run.target_service}"
        events.append({"timestamp": run.window_start, "kind": "simulation", "severity": None,
                       "title": f"Simulation #{run.id} started: {label}", "incident_id": run.incident_id})
    for d, name in session.execute(select(Deployment, Service.name).join(Service, Deployment.service_id == Service.id)
                                   .order_by(Deployment.timestamp.desc()).limit(limit)).all():
        events.append({"timestamp": d.timestamp, "kind": "deployment", "severity": None,
                       "title": f"Deployed {name} {d.version}", "incident_id": None})
    for rep in session.scalars(select(InvestigationReport).order_by(InvestigationReport.id.desc()).limit(limit)):
        events.append({"timestamp": rep.created_at, "kind": "investigation", "severity": None,
                       "title": f"Investigation report for INC-{rep.incident_id:04d} ({rep.mode})",
                       "incident_id": rep.incident_id})
    rows = session.execute(
        select(RootCausePrediction.incident_id, func.max(RootCausePrediction.created_at))
        .group_by(RootCausePrediction.incident_id).order_by(func.max(RootCausePrediction.created_at).desc())
        .limit(limit)).all()
    for iid, ts in rows:
        top = session.scalar(select(RootCausePrediction).where(RootCausePrediction.incident_id == iid,
                                                                RootCausePrediction.rank == 1))
        if top:
            events.append({"timestamp": ts, "kind": "rca", "severity": None,
                           "title": f"Root cause ranking for INC-{iid:04d}: {top.service.name} first",
                           "incident_id": iid})
    events.sort(key=lambda e: e["timestamp"], reverse=True)
    return events[:limit]
