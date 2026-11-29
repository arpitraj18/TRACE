"""Method B: Isolation Forest.

Intuition: build many random decision trees that split the data at random
thresholds. A normal sample sits in a dense crowd, so it takes many random
splits to isolate it. An anomaly is "few and different", so it is isolated after
only a few splits. The average path length across the trees becomes the anomaly
score: short path = anomalous.

Feature preparation: services have very different normal values (auth latency
~35 ms, order latency ~210 ms). We therefore convert each metric into a
per-service z-score using the mean and standard deviation of that service's
*normal* training data. One Isolation Forest can then be shared by all services.

Score convention: we report `-score_samples()` from scikit-learn, so a HIGHER
score means MORE anomalous. The decision threshold is the 99.5th percentile of
scores on normal training data, i.e. we accept roughly 0.5% false alarms on
normal data by design.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime, timezone
from pathlib import Path

import joblib
import numpy as np
import pandas as pd
from sklearn.ensemble import IsolationForest

from app.ml.anomaly_detection.statistical import floored_std
from app.telemetry.simulator import METRICS

MODEL_VERSION = "isolation-forest-v1"


@dataclass
class IsolationForestDetector:
    n_estimators: int = 200
    threshold_quantile: float = 0.995
    random_state: int = 42
    model: IsolationForest | None = None
    baselines: dict[str, dict[str, tuple[float, float]]] = field(default_factory=dict)
    threshold: float = 0.0
    trained_at: str = ""
    training_rows: int = 0

    # -- feature preparation -------------------------------------------------------
    def _features(self, metrics: pd.DataFrame) -> tuple[np.ndarray, np.ndarray]:
        """Return (z-feature matrix, mask of rows whose service has a baseline)."""
        z = np.zeros((len(metrics), len(METRICS)))
        known = metrics["service"].isin(self.baselines).to_numpy()
        for svc, idx in metrics.groupby("service").indices.items():
            base = self.baselines.get(svc)
            if not base:
                continue
            for j, m in enumerate(METRICS):
                mean, std = base[m]
                z[idx, j] = (metrics[m].to_numpy(dtype=float)[idx] - mean) / std
        return z, known

    def fit(self, normal_metrics: pd.DataFrame) -> IsolationForestDetector:
        """Fit on telemetry that is known to be normal (no injected fault)."""
        if normal_metrics.empty:
            raise ValueError("Cannot train Isolation Forest on an empty dataset")
        self.baselines = {}
        for svc, grp in normal_metrics.groupby("service"):
            self.baselines[str(svc)] = {
                m: (float(grp[m].mean()), floored_std(m, float(grp[m].mean()), float(grp[m].std(ddof=1))))
                for m in METRICS
            }
        X, _ = self._features(normal_metrics)
        self.model = IsolationForest(
            n_estimators=self.n_estimators, max_samples=256, contamination="auto",
            random_state=self.random_state, n_jobs=1,
        ).fit(X)
        train_scores = -self.model.score_samples(X)
        self.threshold = float(np.quantile(train_scores, self.threshold_quantile))
        self.trained_at = datetime.now(timezone.utc).isoformat()
        self.training_rows = int(len(normal_metrics))
        return self

    def score(self, metrics: pd.DataFrame) -> pd.DataFrame:
        """Return if_score, if_flag, if_top_metric aligned with `metrics.index`."""
        if self.model is None:
            raise RuntimeError("Isolation Forest is not trained")
        out = pd.DataFrame(index=metrics.index)
        out["if_score"] = 0.0
        out["if_flag"] = False
        out["if_top_metric"] = ""
        if metrics.empty:
            return out
        X, known = self._features(metrics)
        scores = np.where(known, -self.model.score_samples(X), 0.0)
        out["if_score"] = np.round(scores, 5)
        out["if_flag"] = known & (scores > self.threshold)
        top_idx = np.argmax(np.abs(X), axis=1)
        out["if_top_metric"] = np.where(known, np.array(METRICS, dtype=object)[top_idx], "")
        for j, m in enumerate(METRICS):
            out[f"dev_{m}"] = np.round(X[:, j], 4)
        return out

    # -- persistence -------------------------------------------------------------------
    def save(self, path: Path) -> None:
        path.parent.mkdir(parents=True, exist_ok=True)
        joblib.dump(
            {
                "version": MODEL_VERSION, "model": self.model, "baselines": self.baselines,
                "threshold": self.threshold, "threshold_quantile": self.threshold_quantile,
                "trained_at": self.trained_at, "training_rows": self.training_rows,
                "n_estimators": self.n_estimators,
            },
            path,
        )

    @classmethod
    def load(cls, path: Path) -> IsolationForestDetector:
        data = joblib.load(path)
        det = cls(n_estimators=data["n_estimators"], threshold_quantile=data["threshold_quantile"])
        det.model = data["model"]
        det.baselines = data["baselines"]
        det.threshold = data["threshold"]
        det.trained_at = data["trained_at"]
        det.training_rows = data["training_rows"]
        return det
