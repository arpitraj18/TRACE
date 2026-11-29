"""The detection -> correlation pipeline, shared by offline experiments and the API.

    metrics ──> statistical detector ─┐
           └──> Isolation Forest ─────┴─> scores ──> flagged anomalies ──> correlate() ──> incidents
"""
from __future__ import annotations

import pandas as pd

from app.ml.anomaly_detection.isolation_forest import IsolationForestDetector
from app.ml.anomaly_detection.statistical import detect_statistical
from app.ml.correlation import IncidentCandidate, correlate, enrich_anomalies

METHOD_COLUMNS = {
    "statistical": ("stat_flag", "stat_score", "stat_top_metric"),
    "isolation_forest": ("if_flag", "if_score", "if_top_metric"),
}


def score_metrics(
    metrics: pd.DataFrame,
    detector: IsolationForestDetector | None,
    window: int = 20,
    threshold: float = 3.5,
) -> pd.DataFrame:
    """Run both detectors and return one score row per metrics row (same index)."""
    scores = detect_statistical(metrics, window=window, threshold=threshold)
    if detector is not None:
        scores = scores.join(detector.score(metrics))
    else:
        scores["if_score"], scores["if_flag"], scores["if_top_metric"] = 0.0, False, ""
    return scores


def flagged_anomalies(metrics: pd.DataFrame, scores: pd.DataFrame, method: str) -> pd.DataFrame:
    flag, score, top = METHOD_COLUMNS[method]
    rows = metrics.join(scores)[lambda d: d[flag]]
    return pd.DataFrame(
        {
            "anomaly_id": rows.index.astype(int),
            "service": rows["service"],
            "timestamp": rows["timestamp"],
            "score": rows[score].astype(float),
            "top_metric": rows[top],
            "error_rate": rows["error_rate"].astype(float),
        }
    ).reset_index(drop=True)


def detect_incidents(
    metrics: pd.DataFrame,
    scores: pd.DataFrame,
    logs: pd.DataFrame | None,
    spans: pd.DataFrame | None,
    dependencies: dict[str, list[str]],
    method: str,
    step_seconds: int,
) -> list[IncidentCandidate]:
    anomalies = flagged_anomalies(metrics, scores, method)
    enriched = enrich_anomalies(anomalies, logs if logs is not None else pd.DataFrame(),
                                spans if spans is not None else pd.DataFrame(), step_seconds)
    return correlate(enriched, dependencies, max_gap_seconds=4 * step_seconds)
