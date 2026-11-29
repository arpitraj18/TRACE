"""Telemetry storage: ingest records, and load them back as pandas DataFrames for ML."""
from __future__ import annotations

from collections.abc import Iterable
from datetime import datetime, timedelta
from typing import Any

import pandas as pd
from sqlalchemy import func, insert, select
from sqlalchemy.orm import Session

from app.core.errors import NotFoundError, TraceError
from app.models import Deployment, LogRecord, Service, TelemetryRecord, TraceSpan
from app.telemetry.simulator import METRICS
from app.telemetry.topology import SERVICES


def ensure_services(session: Session) -> dict[str, int]:
    """Insert the six simulated services if missing; return {name: id}."""
    existing = {s.name: s for s in session.scalars(select(Service))}
    for name, p in SERVICES.items():
        if name not in existing:
            svc = Service(name=name, display_name=p.display_name, description=p.description,
                          tier=p.tier, dependencies=list(p.dependencies))
            session.add(svc)
            existing[name] = svc
    session.flush()
    return {name: s.id for name, s in existing.items()}


def service_ids(session: Session) -> dict[str, int]:
    return dict(session.execute(select(Service.name, Service.id)).all())


def dependency_map(session: Session) -> dict[str, list[str]]:
    return {s.name: list(s.dependencies or []) for s in session.scalars(select(Service))}


def get_service(session: Session, name: str) -> Service:
    svc = session.scalar(select(Service).where(Service.name == name))
    if svc is None:
        raise NotFoundError(f"Service '{name}' not found")
    return svc


def _insert_ignore(session: Session, model: Any, rows: list[dict], conflict: list[str] | None = None) -> int:
    """Bulk insert; with `conflict` columns, silently skip rows that already exist.

    Returns the number of rows actually inserted (RETURNING only yields new rows).
    """
    if not rows:
        return 0
    dialect = session.get_bind().dialect.name
    if dialect == "postgresql":
        from sqlalchemy.dialects.postgresql import insert as dialect_insert
    elif dialect == "sqlite":
        from sqlalchemy.dialects.sqlite import insert as dialect_insert
    else:  # pragma: no cover - other databases are not supported
        dialect_insert = insert
    stmt = dialect_insert(model)
    if conflict:
        stmt = stmt.on_conflict_do_nothing(index_elements=conflict)
    stmt = stmt.returning(model.id)
    total = 0
    for i in range(0, len(rows), 2000):
        total += len(session.execute(stmt, rows[i: i + 2000]).all())
    return total


def _resolve(ids: dict[str, int], service: str) -> int:
    if service not in ids:
        raise TraceError(f"Unknown service '{service}'. Known services: {', '.join(sorted(ids))}")
    return ids[service]


def store_frames(
    session: Session,
    metrics: pd.DataFrame,
    logs: pd.DataFrame | None = None,
    spans: pd.DataFrame | None = None,
    deployments: pd.DataFrame | None = None,
    source: str = "simulator",
    simulation_run_id: int | None = None,
) -> dict[str, int]:
    ids = service_ids(session)
    metric_rows = [
        {"service_id": _resolve(ids, r["service"]), "timestamp": pd.Timestamp(r["timestamp"]).to_pydatetime(),
         **{m: float(r[m]) for m in METRICS}, "source": source, "simulation_run_id": simulation_run_id}
        for r in metrics.to_dict("records")
    ]
    counts = {"metrics": _insert_ignore(session, TelemetryRecord, metric_rows, ["service_id", "timestamp"])}

    def clean(v: Any) -> Any:
        return None if v is None or (isinstance(v, float) and pd.isna(v)) else v

    if logs is not None and not logs.empty:
        counts["logs"] = _insert_ignore(session, LogRecord, [
            {"service_id": _resolve(ids, r["service"]), "timestamp": pd.Timestamp(r["timestamp"]).to_pydatetime(),
             "severity": r["severity"], "message": r["message"], "trace_id": clean(r.get("trace_id")),
             "span_id": clean(r.get("span_id")), "simulation_run_id": simulation_run_id}
            for r in logs.to_dict("records")
        ])
    if spans is not None and not spans.empty:
        counts["spans"] = _insert_ignore(session, TraceSpan, [
            {"trace_id": r["trace_id"], "span_id": r["span_id"], "parent_span_id": clean(r.get("parent_span_id")),
             "service_id": _resolve(ids, r["service"]), "operation": r["operation"],
             "start_time": pd.Timestamp(r["start_time"]).to_pydatetime(), "duration_ms": float(r["duration_ms"]),
             "status_code": r["status_code"], "attributes": {}, "simulation_run_id": simulation_run_id}
            for r in spans.to_dict("records")
        ])
    if deployments is not None and not deployments.empty:
        counts["deployments"] = _insert_ignore(session, Deployment, [
            {"service_id": _resolve(ids, r["service"]), "timestamp": pd.Timestamp(r["timestamp"]).to_pydatetime(),
             "version": r["version"], "description": r.get("description") or "",
             "simulation_run_id": simulation_run_id}
            for r in deployments.to_dict("records")
        ])
    session.flush()
    return counts


def ingest_payload(session: Session, payload: dict[str, list[dict]]) -> dict[str, int]:
    """Ingest an API payload (see schemas.telemetry.TelemetryIngestRequest)."""
    frames = {k: pd.DataFrame(v) for k, v in payload.items() if v}
    metrics = frames.get("metrics", pd.DataFrame(columns=["timestamp", "service", *METRICS]))
    return store_frames(session, metrics, frames.get("logs"), frames.get("spans"), frames.get("deployments"),
                        source="api")


def latest_timestamp(session: Session) -> datetime | None:
    return session.scalar(select(func.max(TelemetryRecord.timestamp)))


def load_frames(
    session: Session, start: datetime, end: datetime, services: Iterable[str] | None = None,
    include_logs: bool = True, include_spans: bool = True,
) -> tuple[pd.DataFrame, pd.DataFrame, pd.DataFrame, pd.DataFrame]:
    """Load telemetry for [start, end] as (metrics, logs, spans, deployments) DataFrames."""
    svc_filter = list(services) if services else None

    def q(model, ts_col, cols):
        stmt = select(Service.name.label("service"), *cols).join(Service, model.service_id == Service.id)
        stmt = stmt.where(ts_col >= start, ts_col <= end)
        if svc_filter:
            stmt = stmt.where(Service.name.in_(svc_filter))
        return pd.DataFrame(session.execute(stmt.order_by(ts_col)).mappings().all())

    metrics = q(TelemetryRecord, TelemetryRecord.timestamp,
                [TelemetryRecord.timestamp, *[getattr(TelemetryRecord, m) for m in METRICS]])
    if metrics.empty:
        metrics = pd.DataFrame(columns=["service", "timestamp", *METRICS])
    logs = q(LogRecord, LogRecord.timestamp, [LogRecord.timestamp, LogRecord.severity, LogRecord.message,
                                               LogRecord.trace_id, LogRecord.span_id]) if include_logs else pd.DataFrame()
    spans = q(TraceSpan, TraceSpan.start_time,
              [TraceSpan.trace_id, TraceSpan.span_id, TraceSpan.parent_span_id, TraceSpan.operation,
               TraceSpan.start_time, TraceSpan.duration_ms, TraceSpan.status_code]) if include_spans else pd.DataFrame()
    deployments = q(Deployment, Deployment.timestamp,
                    [Deployment.timestamp, Deployment.version, Deployment.description])
    for df, col in ((metrics, "timestamp"), (logs, "timestamp"), (spans, "start_time"), (deployments, "timestamp")):
        if not df.empty:
            df[col] = pd.to_datetime(df[col], utc=True)
    for m in METRICS:
        if m in metrics:
            metrics[m] = metrics[m].astype(float)
    return metrics.reset_index(drop=True), logs, spans, deployments


def window_bounds(session: Session, minutes: int) -> tuple[datetime, datetime]:
    """A window of `minutes` ending at the latest telemetry sample (the 'data clock')."""
    end = latest_timestamp(session)
    if end is None:
        from app.core.timeutils import utcnow

        end = utcnow()
    return end - timedelta(minutes=minutes), end
