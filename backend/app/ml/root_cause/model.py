"""XGBoost root-cause ranking.

Training data: one row per (incident, service). Label 1 = this service is the
injected root cause, 0 = it is not (affected or unaffected).

At prediction time we score every candidate service of an incident and sort by
score. We call the output a **ranking score**, not a probability: XGBoost's
output is not calibrated (a score of 0.9 does not mean "90% chance"), and with
only ~6 candidates per incident what matters is the ORDER.

Explanations: XGBoost can compute SHAP-style feature contributions natively
(`pred_contribs=True`). For each candidate we get "how much each feature pushed
this service's score up or down" in log-odds units. We turn the largest
contributions into a short plain-English explanation.
"""
from __future__ import annotations

import json
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

import numpy as np
import pandas as pd
import xgboost as xgb

from app.ml.root_cause.features import FEATURES

MODEL_NAME = "xgboost-root-cause-v1"

DEFAULT_PARAMS: dict[str, Any] = {
    "n_estimators": 250,
    "max_depth": 3,
    "learning_rate": 0.08,
    "subsample": 0.9,
    "colsample_bytree": 0.9,
    "min_child_weight": 2,
    "reg_lambda": 1.0,
    "objective": "binary:logistic",
    "eval_metric": "logloss",
    "random_state": 42,
    "n_jobs": 1,
}


@dataclass
class RankedCandidate:
    service: str
    rank: int
    score: float
    features: dict[str, float]
    contributions: dict[str, float]
    explanation: str


def _phrase(feature: str, value: float, positive: bool) -> str:
    if feature == "time_since_first_anomaly_s":
        if value <= 0:
            return "it was the first service to behave anomalously"
        return f"its first anomaly came {value:.0f}s after the incident began"
    if feature == "anomalous_dependencies":
        if value == 0:
            return "none of the services it calls were anomalous"
        return f"{int(value)} of the services it calls were anomalous (it may be a victim)"
    if feature == "num_downstream_failures":
        if value == 0:
            return "no services depending on it were anomalous"
        return f"{int(value)} service(s) that depend on it were also anomalous"
    if feature == "recent_deployment":
        return "it was deployed shortly before the incident" if value else "it had no recent deployment"
    if feature == "error_log_count":
        return f"it emitted {int(value)} error-level log lines"
    if feature == "anomaly_score":
        return f"its peak anomaly score was {value:.3f}"
    if feature == "anomaly_count":
        return f"it had {int(value)} anomalous samples"
    labels = {
        "cpu_dev": "CPU", "memory_dev": "memory", "latency_dev": "latency",
        "error_rate_dev": "error rate", "db_connections_dev": "DB connections",
        "request_drop_dev": "request volume (drop)",
    }
    return f"{labels.get(feature, feature)} deviated {value:.1f} standard deviations from baseline"


def explain(features: dict[str, float], contributions: dict[str, float], top_n: int = 3) -> str:
    ordered = sorted(contributions.items(), key=lambda kv: kv[1], reverse=True)
    pos = [(f, c) for f, c in ordered if c > 0.05][:top_n]
    neg = [(f, c) for f, c in reversed(ordered) if c < -0.05][:1]
    parts = []
    if pos:
        parts.append("Ranked up because " + "; ".join(_phrase(f, features[f], True) for f, _ in pos) + ".")
    if neg:
        f, _ = neg[0]
        parts.append("Ranked down because " + _phrase(f, features[f], False) + ".")
    return " ".join(parts) or "No single feature dominated this score."


class RootCauseModel:
    def __init__(self, params: dict[str, Any] | None = None):
        self.params = {**DEFAULT_PARAMS, **(params or {})}
        self.model = xgb.XGBClassifier(**self.params)
        self.metadata: dict[str, Any] = {}

    def fit(self, X: pd.DataFrame, y: pd.Series | np.ndarray) -> RootCauseModel:
        positives = float(np.sum(y))
        negatives = float(len(y) - positives)
        # Each incident has 1 root and ~5 non-roots; re-weight so both classes matter equally.
        self.model.set_params(scale_pos_weight=negatives / max(positives, 1.0))
        self.model.fit(X[FEATURES], y)
        self.metadata = {
            "model_name": MODEL_NAME,
            "trained_at": datetime.now(timezone.utc).isoformat(),
            "features": FEATURES,
            "training_rows": int(len(X)),
            "positive_rows": int(positives),
            "params": {k: v for k, v in self.params.items()},
        }
        return self

    def scores(self, X: pd.DataFrame) -> np.ndarray:
        return self.model.predict_proba(X[FEATURES])[:, 1]

    def contributions(self, X: pd.DataFrame) -> np.ndarray:
        booster = self.model.get_booster()
        contrib = booster.predict(xgb.DMatrix(X[FEATURES], feature_names=FEATURES), pred_contribs=True)
        return contrib[:, :-1]  # last column is the bias term

    def rank(self, candidates: pd.DataFrame) -> list[RankedCandidate]:
        """Rank one incident's candidates (index = service name)."""
        if candidates.empty:
            return []
        s = self.scores(candidates)
        c = self.contributions(candidates)
        order = np.argsort(-s, kind="stable")
        ranked = []
        for rank, i in enumerate(order, start=1):
            feats = {f: float(candidates.iloc[i][f]) for f in FEATURES}
            contribs = {f: round(float(c[i, j]), 4) for j, f in enumerate(FEATURES)}
            ranked.append(
                RankedCandidate(
                    service=str(candidates.index[i]), rank=rank, score=round(float(s[i]), 4),
                    features=feats, contributions=contribs, explanation=explain(feats, contribs),
                )
            )
        return ranked

    def feature_importance(self) -> dict[str, float]:
        gain = self.model.get_booster().get_score(importance_type="gain")
        total = sum(gain.values()) or 1.0
        return {f: round(gain.get(f, 0.0) / total, 4) for f in FEATURES}

    def save(self, directory: Path) -> None:
        directory.mkdir(parents=True, exist_ok=True)
        self.model.save_model(directory / "root_cause_xgb.json")
        meta = {**self.metadata, "feature_importance": self.feature_importance()}
        (directory / "root_cause_meta.json").write_text(json.dumps(meta, indent=2))

    @classmethod
    def load(cls, directory: Path) -> RootCauseModel:
        inst = cls()
        inst.model.load_model(directory / "root_cause_xgb.json")
        meta_path = directory / "root_cause_meta.json"
        inst.metadata = json.loads(meta_path.read_text()) if meta_path.exists() else {}
        return inst


# --------------------------------------------------------------------------------
# Baselines: simple rules the ML model must beat to justify its existence.
# --------------------------------------------------------------------------------
def rank_by_earliest_anomaly(candidates: pd.DataFrame) -> list[str]:
    """The service that went wrong first is the root cause (ties: higher anomaly score)."""
    df = candidates.assign(_neg=-candidates["anomaly_score"])
    return list(df.sort_values(["time_since_first_anomaly_s", "_neg"], kind="stable").index)


def rank_by_anomaly_score(candidates: pd.DataFrame) -> list[str]:
    """The most anomalous service is the root cause."""
    return list(candidates.sort_values("anomaly_score", ascending=False, kind="stable").index)


def rank_heuristic(candidates: pd.DataFrame) -> list[RankedCandidate]:
    """Fallback used by the API when no trained model is available (clearly labelled)."""
    order = rank_by_earliest_anomaly(candidates)
    out = []
    for rank, svc in enumerate(order, start=1):
        feats = {f: float(candidates.loc[svc, f]) for f in FEATURES}
        out.append(
            RankedCandidate(svc, rank, round(1.0 / rank, 4), feats, {},
                            "Heuristic fallback (no trained model): ordered by earliest anomaly.")
        )
    return out
