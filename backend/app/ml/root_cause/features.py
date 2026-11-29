"""Feature engineering for root-cause ranking.

For one incident we build ONE ROW PER SERVICE ("candidate"). Each row describes
how that service behaved during the incident compared with its own recent normal
behaviour, plus where it sits in the dependency graph. XGBoost then learns which
patterns distinguish the service that *caused* the incident from services that
were merely *affected*.

The exact same function is used by offline training (ml/train_root_cause_model.py)
and by the live API, so the model always sees identically computed features.
"""
from __future__ import annotations

from collections import deque
from datetime import datetime, timedelta

import numpy as np
import pandas as pd

from app.ml.anomaly_detection.statistical import floored_std

FEATURES: list[str] = [
    "cpu_dev",
    "memory_dev",
    "latency_dev",
    "error_rate_dev",
    "db_connections_dev",
    "request_drop_dev",
    "anomaly_score",
    "anomaly_count",
    "time_since_first_anomaly_s",
    "num_downstream_failures",
    "anomalous_dependencies",
    "recent_deployment",
    "error_log_count",
]

FEATURE_DESCRIPTIONS: dict[str, str] = {
    "cpu_dev": "Peak CPU deviation from the service's pre-incident baseline (in standard deviations).",
    "memory_dev": "Peak memory deviation from baseline (standard deviations).",
    "latency_dev": "Peak latency deviation from baseline (standard deviations).",
    "error_rate_dev": "Peak error-rate deviation from baseline (standard deviations).",
    "db_connections_dev": "Peak database-connection deviation from baseline (standard deviations).",
    "request_drop_dev": "Largest drop in request count below baseline (standard deviations).",
    "anomaly_score": "Highest Isolation Forest anomaly score during the incident.",
    "anomaly_count": "Number of anomalous samples for this service during the incident.",
    "time_since_first_anomaly_s": "Seconds between the incident's first anomaly and this service's first "
                                  "anomaly (window length + 1 step if never anomalous).",
    "num_downstream_failures": "How many services that depend on this service (directly or indirectly) "
                               "were anomalous.",
    "anomalous_dependencies": "How many of the services this service calls were anomalous.",
    "recent_deployment": "1 if the service was deployed in the 15 minutes before or during the incident.",
    "error_log_count": "Number of ERROR/CRITICAL log lines from the service during the incident.",
}

DEV_METRICS = {
    "cpu_dev": "cpu_usage",
    "memory_dev": "memory_usage",
    "latency_dev": "latency_ms",
    "error_rate_dev": "error_rate",
    "db_connections_dev": "db_connections",
}

BASELINE_STEPS = 20
DEPLOYMENT_LOOKBACK = timedelta(minutes=15)
DEV_CLIP = 100.0


def dependents_map(dependencies: dict[str, list[str]]) -> dict[str, set[str]]:
    """For each service, every service that (transitively) calls it."""
    callers: dict[str, set[str]] = {s: set() for s in dependencies}
    for svc, deps in dependencies.items():
        for d in deps:
            callers.setdefault(d, set()).add(svc)
    result: dict[str, set[str]] = {}
    for svc in callers:
        seen: set[str] = set()
        queue = deque(callers.get(svc, set()))
        while queue:
            c = queue.popleft()
            if c not in seen:
                seen.add(c)
                queue.extend(callers.get(c, set()))
        result[svc] = seen
    return result


def build_candidate_features(
    metrics: pd.DataFrame,
    scores: pd.DataFrame,
    incident_start: datetime,
    incident_end: datetime,
    dependencies: dict[str, list[str]],
    step_seconds: int,
    logs: pd.DataFrame | None = None,
    deployments: pd.DataFrame | None = None,
    fallback_baselines: dict[str, dict[str, tuple[float, float]]] | None = None,
    flag_column: str = "if_flag",
) -> pd.DataFrame:
    """Return one row per service with the columns in FEATURES (index = service name).

    `metrics`: timestamp, service, six metric columns (should include >= 20 steps
               before the incident for the baseline).
    `scores`:  aligned with `metrics.index`; needs `if_score` and the flag column
               of the detector that created the incident.
    """
    step = timedelta(seconds=step_seconds)
    win_start, win_end = incident_start - step, incident_end
    base_start, base_end = incident_start - BASELINE_STEPS * step, incident_start - 2 * step
    window_seconds = (win_end - win_start).total_seconds() + step_seconds

    data = metrics.join(scores[[c for c in ["if_score", flag_column] if c in scores.columns]])
    ts = data["timestamp"]
    in_window = data[(ts >= win_start) & (ts <= win_end)]
    in_base = data[(ts >= base_start) & (ts <= base_end)]

    flagged = in_window[in_window[flag_column]] if flag_column in in_window else in_window.iloc[0:0]
    anomalous_services = set(flagged["service"])
    first_anomaly = flagged.groupby("service")["timestamp"].min()
    incident_first = first_anomaly.min() if not first_anomaly.empty else pd.Timestamp(incident_start)
    dependents = dependents_map(dependencies)

    services = sorted(set(metrics["service"]) | set(dependencies))
    rows: dict[str, dict[str, float]] = {}
    for svc in services:
        w = in_window[in_window["service"] == svc]
        b = in_base[in_base["service"] == svc]
        row: dict[str, float] = {}

        def baseline(metric: str) -> tuple[float, float]:
            if len(b) >= 5:
                mean = float(b[metric].mean())
                return mean, floored_std(metric, mean, float(b[metric].std(ddof=1)))
            if fallback_baselines and svc in fallback_baselines:
                return fallback_baselines[svc][metric]
            if len(w):
                mean = float(w[metric].median())
                return mean, floored_std(metric, mean, 0.0)
            return 0.0, 1.0

        for feat, metric in DEV_METRICS.items():
            if w.empty:
                row[feat] = 0.0
                continue
            mean, std = baseline(metric)
            row[feat] = float(np.clip((w[metric].max() - mean) / std, 0, DEV_CLIP))
        if w.empty:
            row["request_drop_dev"] = 0.0
        else:
            mean, std = baseline("request_count")
            row["request_drop_dev"] = float(np.clip((mean - w["request_count"].min()) / std, 0, DEV_CLIP))

        row["anomaly_score"] = float(w["if_score"].max()) if "if_score" in w and len(w) else 0.0
        svc_flags = flagged[flagged["service"] == svc]
        row["anomaly_count"] = float(len(svc_flags))
        if svc in first_anomaly.index:
            row["time_since_first_anomaly_s"] = max(
                0.0, (pd.Timestamp(first_anomaly[svc]) - pd.Timestamp(incident_first)).total_seconds()
            )
        else:
            row["time_since_first_anomaly_s"] = window_seconds
        row["num_downstream_failures"] = float(len(dependents.get(svc, set()) & anomalous_services))
        row["anomalous_dependencies"] = float(
            sum(1 for d in dependencies.get(svc, []) if d in anomalous_services)
        )
        recent = 0.0
        if deployments is not None and not deployments.empty:
            d = deployments[deployments["service"] == svc]
            dts = d["timestamp"]
            recent = float(((dts >= incident_start - DEPLOYMENT_LOOKBACK) & (dts <= incident_end)).any())
        row["recent_deployment"] = recent
        errors = 0.0
        if logs is not None and not logs.empty:
            lts = logs["timestamp"]
            errors = float(
                (
                    (logs["service"] == svc)
                    & logs["severity"].isin(["ERROR", "CRITICAL"])
                    & (lts >= win_start)
                    & (lts <= win_end + step)
                ).sum()
            )
        row["error_log_count"] = errors
        rows[svc] = row

    return pd.DataFrame.from_dict(rows, orient="index")[FEATURES]
