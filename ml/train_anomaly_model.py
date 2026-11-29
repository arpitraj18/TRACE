"""Train the Isolation Forest anomaly detector.

Usage:  python ml/train_anomaly_model.py

Training data = telemetry we KNOW is normal, taken only from TRAINING scenarios:
  * all normal-only training scenarios, and
  * the pre-fault part of each training fault scenario (steps before fault start - 2).
Test scenarios are never touched here, which keeps the evaluation honest.

Output: backend/app/ml/artifacts/isolation_forest.joblib
"""
from __future__ import annotations

import json

import pandas as pd

from common import ARTIFACTS_DIR, load_dataset
from app.ml.anomaly_detection.isolation_forest import IsolationForestDetector


def normal_training_rows(ds) -> pd.DataFrame:
    train_ids = set(ds.split["train"])
    parts = []
    for scn in ds.scenarios:
        if scn["scenario_id"] not in train_ids:
            continue
        metrics, *_ = ds.frames(scn["scenario_id"])
        if scn["fault_type"] == "none":
            parts.append(metrics)
        else:
            cutoff = pd.Timestamp(scn["fault_start"]) - pd.Timedelta(seconds=60)
            parts.append(metrics[metrics["timestamp"] < cutoff])
    return pd.concat(parts, ignore_index=True)


def main() -> None:
    ds = load_dataset()
    normal = normal_training_rows(ds)
    detector = IsolationForestDetector().fit(normal)
    path = ARTIFACTS_DIR / "isolation_forest.joblib"
    detector.save(path)
    info = {"artifact": str(path.relative_to(path.parents[4])), "training_rows": detector.training_rows,
            "threshold": round(detector.threshold, 5), "services": sorted(detector.baselines)}
    print(json.dumps(info, indent=2))


if __name__ == "__main__":
    main()
