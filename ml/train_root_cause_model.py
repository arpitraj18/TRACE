"""Train the XGBoost root-cause ranking model.

Usage:  python ml/train_root_cause_model.py [--method isolation_forest|statistical]

For every TRAINING fault scenario we run the real pipeline (detect anomalies ->
correlate into incidents), find the incident that matches the injected fault, and
build one feature row per service. Label = 1 for the injected root service.

Why train on pipeline output instead of on the ground-truth window? Because at
prediction time the model only ever sees incidents produced by the pipeline. If
the detector misses the first minute of a fault, the model must cope with that.

Output: backend/app/ml/artifacts/root_cause_xgb.json + root_cause_meta.json
        data/processed/rca_features_train.csv (for inspection)
"""
from __future__ import annotations

import argparse
import json

import pandas as pd

from common import ARTIFACTS_DIR, PROCESSED_DIR, load_dataset, scenario_features, settings
from app.ml.anomaly_detection.isolation_forest import IsolationForestDetector
from app.ml.root_cause.features import FEATURES
from app.ml.root_cause.model import RootCauseModel


def build_feature_table(ds, ids, detector, method) -> tuple[pd.DataFrame, int]:
    rows, missed = [], 0
    for sid in ids:
        if ds.scenario(sid)["fault_type"] == "none":
            continue
        feats, inc, _ = scenario_features(ds, sid, detector, method)
        if feats is None:
            missed += 1
            continue
        rows.append(feats)
    return pd.concat(rows), missed


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--method", default=settings().detection_method,
                        choices=["isolation_forest", "statistical"])
    args = parser.parse_args()
    ds = load_dataset()
    detector = IsolationForestDetector.load(ARTIFACTS_DIR / "isolation_forest.joblib")
    table, missed = build_feature_table(ds, ds.split["train"], detector, args.method)
    table.to_csv(PROCESSED_DIR / "rca_features_train.csv", index_label="service")
    model = RootCauseModel().fit(table[FEATURES], table["label"])
    model.metadata.update({
        "detection_method": args.method,
        "training_incidents": int(table["scenario_id"].nunique()),
        "training_scenarios_without_detected_incident": missed,
    })
    model.save(ARTIFACTS_DIR)
    print(json.dumps({k: model.metadata[k] for k in
                      ("model_name", "training_rows", "training_incidents",
                       "training_scenarios_without_detected_incident", "detection_method")}, indent=2))
    print("Feature importance (gain share):")
    for f, v in sorted(model.feature_importance().items(), key=lambda kv: -kv[1]):
        print(f"  {f:28s} {v:.3f}")


if __name__ == "__main__":
    main()
