"""Method A: statistical anomaly detection with rolling z-scores.

Idea in one sentence: "a value is unusual if it is many standard deviations away
from what this service normally looked like in the recent past".

For every service and metric we keep a window of the last `window` *normal*
values. For a new value x:

    z = (x - mean(window)) / std(window)

If |z| > threshold for any metric, the sample is anomalous. The anomaly score is
the largest |z| across the six metrics, and `top_metric` is the metric that
produced it (this is the explanation shown to users).

Two practical details:
* Anomalous values are NOT added to the baseline window. Otherwise, during a
  ten-minute incident the "normal" window would fill up with incident values and
  the detector would stop firing (it would "get used to" the failure). If a
  service stays anomalous for `max_consecutive` samples we accept the new level
  as normal (e.g. after a permanent scaling change).
* The standard deviation is floored. A metric that is almost constant (e.g. an
  error rate of 0.2%) would otherwise produce huge z-scores for tiny changes.
"""
from __future__ import annotations

from collections import deque

import numpy as np
import pandas as pd

from app.telemetry.simulator import METRICS

# Minimum standard deviation per metric (absolute units) and relative to the mean.
ABS_STD_FLOOR = {
    "cpu_usage": 1.5, "memory_usage": 1.5, "latency_ms": 2.0,
    "error_rate": 0.15, "request_count": 2.0, "db_connections": 1.0,
}
REL_STD_FLOOR = 0.03


def floored_std(metric: str, mean: float, std: float) -> float:
    return max(std, ABS_STD_FLOOR[metric], REL_STD_FLOOR * abs(mean))


def detect_statistical(
    metrics: pd.DataFrame,
    window: int = 20,
    threshold: float = 3.5,
    min_history: int = 8,
    max_consecutive: int = 60,
) -> pd.DataFrame:
    """Score every row of `metrics` (columns: timestamp, service, *METRICS).

    Returns a DataFrame aligned with the input index with columns:
    stat_score, stat_flag, stat_top_metric, and z_<metric> for each metric.
    Rows without enough history get score 0 and are never flagged.
    """
    out = pd.DataFrame(index=metrics.index)
    out["stat_score"] = 0.0
    out["stat_flag"] = False
    out["stat_top_metric"] = ""
    for m in METRICS:
        out[f"z_{m}"] = 0.0

    values = metrics[METRICS].to_numpy(dtype=float)
    scores = np.zeros(len(metrics))
    flags = np.zeros(len(metrics), dtype=bool)
    tops = np.empty(len(metrics), dtype=object)
    tops[:] = ""
    zmat = np.zeros((len(metrics), len(METRICS)))

    order = metrics.sort_values(["service", "timestamp"], kind="stable").index
    positions = metrics.index.get_indexer(order)
    services = metrics["service"].to_numpy()

    current_service = None
    history: deque[np.ndarray] = deque(maxlen=window)
    consecutive = 0
    for pos in positions:
        if services[pos] != current_service:
            current_service = services[pos]
            history = deque(maxlen=window)
            consecutive = 0
        x = values[pos]
        if len(history) < min_history:
            history.append(x)
            continue
        h = np.asarray(history)
        mean = h.mean(axis=0)
        std = h.std(axis=0, ddof=1)
        floors = np.array([floored_std(m, mean[i], std[i]) for i, m in enumerate(METRICS)])
        z = (x - mean) / floors
        zmat[pos] = z
        idx = int(np.argmax(np.abs(z)))
        scores[pos] = float(abs(z[idx]))
        tops[pos] = METRICS[idx]
        flags[pos] = scores[pos] > threshold
        if flags[pos]:
            consecutive += 1
            if consecutive >= max_consecutive:  # accept the new level as normal
                history.append(x)
        else:
            consecutive = 0
            history.append(x)

    out["stat_score"] = np.round(scores, 4)
    out["stat_flag"] = flags
    out["stat_top_metric"] = tops
    for i, m in enumerate(METRICS):
        out[f"z_{m}"] = np.round(zmat[:, i], 4)
    return out
