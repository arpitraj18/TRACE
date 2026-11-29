"""Run anomaly detection over a time window of stored telemetry and persist the results."""
from __future__ import annotations

from datetime import datetime, timedelta

from sqlalchemy import func, select
from sqlalchemy.orm import Session, joinedload

from app.core.config import get_settings
from app.core.errors import NotFoundError
from app.ml.pipeline import score_metrics
from app.models import Anomaly, Service
from app.services import ml_registry
from app.services.telemetry_service import _insert_ignore, load_frames, service_ids
from app.telemetry.simulator import METRICS


def detect_window(session: Session, start: datetime, end: datetime) -> dict[str, int]:
    """Score every sample in [start, end] with both detectors; store flagged samples as anomalies."""
    s = get_settings()
    lookback = timedelta(seconds=s.step_seconds * (s.statistical_window + 5))
    metrics, *_ = load_frames(session, start - lookback, end, include_logs=False, include_spans=False)
    if metrics.empty:
        return {"statistical": 0, "isolation_forest": 0, "samples_scored": 0}
    detector = ml_registry.get_detector()
    scores = score_metrics(metrics, detector, s.statistical_window, s.statistical_threshold)
    data = metrics.join(scores)
    data = data[(data["timestamp"] >= start) & (data["timestamp"] <= end)]
    ids = service_ids(session)
    created = {"samples_scored": int(len(data))}
    for method, flag, score, top, dev_prefix, threshold in (
        ("statistical", "stat_flag", "stat_score", "stat_top_metric", "z_", s.statistical_threshold),
        ("isolation_forest", "if_flag", "if_score", "if_top_metric", "dev_", detector.threshold if detector else 0),
    ):
        if method == "isolation_forest" and detector is None:
            created[method] = 0
            continue
        rows = []
        for r in data[data[flag]].to_dict("records"):
            rows.append({
                "service_id": ids[r["service"]], "timestamp": r["timestamp"].to_pydatetime(), "method": method,
                "score": float(r[score]), "threshold": float(threshold), "top_metric": r[top],
                "metric_values": {m: round(float(r[m]), 3) for m in METRICS},
                "metric_deviations": {m: round(float(r.get(f"{dev_prefix}{m}", 0.0)), 3) for m in METRICS},
            })
        created[method] = _insert_ignore(session, Anomaly, rows, ["service_id", "timestamp", "method"])
    session.flush()
    return created


def list_anomalies(
    session: Session, service: str | None = None, method: str | None = None, incident_id: int | None = None,
    start: datetime | None = None, end: datetime | None = None, page: int = 1, page_size: int = 50,
) -> tuple[list[Anomaly], int]:
    stmt = select(Anomaly).join(Service, Anomaly.service_id == Service.id)
    if service:
        stmt = stmt.where(Service.name == service)
    if method:
        stmt = stmt.where(Anomaly.method == method)
    if incident_id is not None:
        stmt = stmt.where(Anomaly.incident_id == incident_id)
    if start:
        stmt = stmt.where(Anomaly.timestamp >= start)
    if end:
        stmt = stmt.where(Anomaly.timestamp <= end)
    total = session.scalar(select(func.count()).select_from(stmt.subquery())) or 0
    items = session.scalars(
        stmt.options(joinedload(Anomaly.service)).order_by(Anomaly.timestamp.desc(), Anomaly.id.desc())
        .offset((page - 1) * page_size).limit(page_size)
    ).all()
    return list(items), int(total)


def get_anomaly(session: Session, anomaly_id: int) -> Anomaly:
    a = session.get(Anomaly, anomaly_id, options=[joinedload(Anomaly.service)])
    if a is None:
        raise NotFoundError(f"Anomaly {anomaly_id} not found")
    return a
