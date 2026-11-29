from __future__ import annotations

from datetime import datetime

from fastapi import APIRouter, Depends, Query
from sqlalchemy.orm import Session

from app.api import serializers
from app.api.deps import Pagination, resolve_range
from app.database.session import get_db
from app.schemas.api import AnomalyOut, DetectRequest, DetectResponse, Page
from app.services import anomaly_service, incident_service

router = APIRouter(prefix="/api/anomalies", tags=["anomalies"])


@router.post("/detect", response_model=DetectResponse)
def detect(body: DetectRequest, db: Session = Depends(get_db)) -> DetectResponse:
    """Run both detectors over stored telemetry; optionally correlate new anomalies into incidents."""
    start, end = resolve_range(db, body.start, body.end, body.minutes)
    result = anomaly_service.detect_window(db, start, end)
    incidents = incident_service.correlate_window(db, start, end) if body.correlate else []
    return DetectResponse(start=start, end=end, samples_scored=result.pop("samples_scored"),
                          anomalies_created=result, incidents_created=[i.id for i in incidents])


@router.get("", response_model=Page[AnomalyOut])
def list_anomalies(service: str | None = None, method: str | None = Query(None, pattern="^(statistical|isolation_forest)$"),
                   incident_id: int | None = None, start: datetime | None = None, end: datetime | None = None,
                   p: Pagination = Depends(), db: Session = Depends(get_db)) -> Page[AnomalyOut]:
    items, total = anomaly_service.list_anomalies(db, service, method, incident_id, start, end, p.page, p.page_size)
    return Page(items=[serializers.anomaly(a) for a in items], total=total, page=p.page, page_size=p.page_size)


@router.get("/{anomaly_id}", response_model=AnomalyOut)
def get_anomaly(anomaly_id: int, db: Session = Depends(get_db)) -> AnomalyOut:
    return serializers.anomaly(anomaly_service.get_anomaly(db, anomaly_id))
