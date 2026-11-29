"""Convert ORM objects into API schemas (kept in one place so contracts stay consistent)."""
from __future__ import annotations

from sqlalchemy.orm import Session

from app.models import Anomaly, Incident, InvestigationReport, RootCausePrediction
from app.schemas.api import (
    AnomalyOut, IncidentDetail, IncidentEvidence, IncidentListItem, IncidentServiceOut, InvestigationReportOut,
    PredictionOut, TimelineEvent,
)
from app.services import incident_service


def prediction(p: RootCausePrediction) -> PredictionOut:
    return PredictionOut(service=p.service.name, rank=p.rank, score=p.score, model_name=p.model_name,
                         features=p.features, contributions=p.contributions, explanation=p.explanation,
                         created_at=p.created_at)


def anomaly(a: Anomaly) -> AnomalyOut:
    return AnomalyOut(id=a.id, service=a.service.name, timestamp=a.timestamp, method=a.method, score=a.score,
                      threshold=a.threshold, top_metric=a.top_metric, metric_values=a.metric_values,
                      metric_deviations=a.metric_deviations, incident_id=a.incident_id)


def incident_item(inc: Incident) -> IncidentListItem:
    preds = sorted(inc.predictions, key=lambda p: p.rank)
    services = [s.service.name for s in sorted(inc.services, key=lambda s: s.first_anomaly_at)]
    return IncidentListItem(
        id=inc.id, number=inc.number, title=inc.title, severity=inc.severity, status=inc.status,
        start_time=inc.start_time, end_time=inc.end_time,
        duration_seconds=int((inc.end_time - inc.start_time).total_seconds()), created_at=inc.created_at,
        services=services, leading_candidate=preds[0].service.name if preds else None,
        leading_score=preds[0].score if preds else None, detection_method=inc.detection_method,
        simulated=inc.simulation_run_id is not None,
    )


def report(r: InvestigationReport) -> InvestigationReportOut:
    return InvestigationReportOut(id=r.id, incident_id=r.incident_id, mode=r.mode, provider=r.provider,
                                  model=r.model, report=r.report, evidence=r.evidence, validation=r.validation,
                                  workflow_trace=r.workflow_trace, created_at=r.created_at)


def incident_detail(session: Session, inc: Incident) -> IncidentDetail:
    item = incident_item(inc)
    rep = incident_service.latest_report(session, inc.id)
    return IncidentDetail(
        **item.model_dump(), summary=inc.summary, resolved_at=inc.resolved_at,
        affected=[IncidentServiceOut(service=s.service.name, first_anomaly_at=s.first_anomaly_at,
                                     anomaly_count=s.anomaly_count, max_score=s.max_score, top_metric=s.top_metric)
                  for s in sorted(inc.services, key=lambda s: s.first_anomaly_at)],
        predictions=[prediction(p) for p in sorted(inc.predictions, key=lambda p: p.rank)],
        timeline=[TimelineEvent(**e) for e in incident_service.timeline(session, inc)],
        evidence=IncidentEvidence(**incident_service.evidence(session, inc)),
        anomaly_count=sum(s.anomaly_count for s in inc.services),
        ground_truth=incident_service.simulation_ground_truth(session, inc),
        latest_report=report(rep) if rep else None,
    )
