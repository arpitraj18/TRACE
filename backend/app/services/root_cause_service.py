"""Run the root-cause model for one incident and store ranked predictions."""
from __future__ import annotations

from datetime import timedelta

from sqlalchemy import delete
from sqlalchemy.orm import Session

from app.core.config import get_settings
from app.ml.pipeline import score_metrics
from app.ml.root_cause.features import BASELINE_STEPS, DEPLOYMENT_LOOKBACK, build_candidate_features
from app.ml.root_cause.model import rank_heuristic
from app.models import Incident, RootCausePrediction
from app.services import incident_service, ml_registry
from app.services.telemetry_service import dependency_map, load_frames, service_ids

HEURISTIC_NAME = "heuristic-earliest-anomaly"


def analyze(session: Session, incident_id: int) -> Incident:
    s = get_settings()
    inc = incident_service.get_incident(session, incident_id)
    step = timedelta(seconds=s.step_seconds)
    lookback = (BASELINE_STEPS + s.statistical_window + 5) * step
    metrics, logs, _, deployments = load_frames(
        session, inc.start_time - max(lookback, DEPLOYMENT_LOOKBACK), inc.end_time + step, include_spans=False
    )
    detector = ml_registry.get_detector()
    scores = score_metrics(metrics, detector, s.statistical_window, s.statistical_threshold)
    flag_col = "if_flag" if inc.detection_method == "isolation_forest" and detector else "stat_flag"
    features = build_candidate_features(
        metrics, scores, inc.start_time, inc.end_time, dependency_map(session), s.step_seconds,
        logs=logs, deployments=deployments,
        fallback_baselines=detector.baselines if detector else None, flag_column=flag_col,
    )
    model = ml_registry.get_rca_model()
    if model is not None:
        ranked, model_name = model.rank(features), model.metadata.get("model_name", "xgboost")
    else:
        ranked, model_name = rank_heuristic(features), HEURISTIC_NAME
    session.execute(delete(RootCausePrediction).where(RootCausePrediction.incident_id == inc.id))
    ids = service_ids(session)
    for c in ranked:
        session.add(RootCausePrediction(
            incident_id=inc.id, service_id=ids[c.service], rank=c.rank, score=c.score, model_name=model_name,
            features={k: round(v, 4) for k, v in c.features.items()}, contributions=c.contributions,
            explanation=c.explanation,
        ))
    session.flush()
    session.expire(inc, ["predictions"])
    return incident_service.get_incident(session, inc.id)
