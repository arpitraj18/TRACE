"""Feature engineering, ranking model, baselines and ranking metrics."""
from datetime import datetime, timezone

import numpy as np
import pandas as pd
import pytest

from app.ml.evaluation.metrics import (
    mean_reciprocal_rank, precision_recall_f1, random_ranking_expectation, rank_of, topk_accuracy,
)
from app.ml.pipeline import detect_incidents, score_metrics
from app.ml.root_cause.features import FEATURES, build_candidate_features, dependents_map
from app.ml.root_cause.model import RootCauseModel, explain, rank_by_anomaly_score, rank_by_earliest_anomaly
from app.services import ml_registry
from app.telemetry.simulator import FaultSpec, simulate
from app.telemetry.topology import SERVICES

T0 = datetime(2026, 1, 1, tzinfo=timezone.utc)
DEPS = {n: list(p.dependencies) for n, p in SERVICES.items()}


def test_ranking_metrics():
    assert rank_of("b", ["a", "b", "c"]) == 2
    assert rank_of("z", ["a"]) is None
    ranks = [1, 2, 4, None]
    assert topk_accuracy(ranks, 1) == 0.25
    assert topk_accuracy(ranks, 3) == 0.5
    assert mean_reciprocal_rank(ranks) == pytest.approx((1 + 0.5 + 0.25) / 4)
    exp = random_ranking_expectation(6)
    assert exp["top1"] == pytest.approx(1 / 6) and exp["top3"] == 0.5
    assert precision_recall_f1(8, 2, 2)["f1"] == pytest.approx(0.8)


def test_dependents_map_is_transitive():
    d = dependents_map(DEPS)
    assert d["auth-service"] == {"payment-service", "order-service"}
    assert d["order-service"] == set()


def pipeline_features(fault: FaultSpec, seed: int):
    det = ml_registry.get_detector()
    assert det is not None, "trained Isolation Forest artifact is required (run ml/train_anomaly_model.py)"
    r = simulate(T0, 80, fault, seed=seed, with_noise_events=False, with_deployments=False)
    m = r.metrics.drop(columns=["gt_anomaly", "gt_role"])
    scores = score_metrics(m, det)
    incidents = detect_incidents(m, scores, r.logs, r.spans, DEPS, "isolation_forest", 30)
    assert incidents, "the injected fault should be detected"
    inc = max(incidents, key=lambda i: len(i.anomaly_ids))
    return build_candidate_features(m, scores, inc.start_time, inc.end_time, DEPS, 30, logs=r.logs,
                                    deployments=r.deployments, fallback_baselines=det.baselines)


def test_features_describe_root_and_victim_correctly():
    f = pipeline_features(FaultSpec("db_connection_exhaustion", "payment-service", 40, 14, 1.0), seed=21)
    assert list(f.columns) == FEATURES
    assert set(f.index) == set(SERVICES)
    root = f.loc["payment-service"]
    assert root["db_connections_dev"] > 5
    assert root["anomalous_dependencies"] == 0
    assert root["num_downstream_failures"] >= 1           # order-service depends on it and is anomalous
    assert f.loc["order-service", "anomalous_dependencies"] >= 1
    assert f.loc["notification-service", "anomaly_count"] <= f.loc["payment-service", "anomaly_count"]


def test_trained_model_ranks_injected_root_first():
    model = ml_registry.get_rca_model()
    assert model is not None, "trained XGBoost artifact is required (run ml/train_root_cause_model.py)"
    f = pipeline_features(FaultSpec("high_latency", "auth-service", 40, 14, 0.9), seed=33)
    ranked = model.rank(f)
    assert ranked[0].service == "auth-service"
    assert [c.rank for c in ranked] == list(range(1, len(ranked) + 1))
    assert all(0 <= c.score <= 1 for c in ranked)
    assert ranked[0].explanation.startswith("Ranked")
    assert set(ranked[0].contributions) == set(FEATURES)


def test_model_trains_on_tiny_table_and_ranks_by_signal(tmp_path):
    rng = np.random.default_rng(0)
    rows = []
    for inc in range(40):
        root = rng.integers(0, 4)
        for svc in range(4):
            feats = {f: float(rng.normal(0, 1)) for f in FEATURES}
            feats["time_since_first_anomaly_s"] = 0.0 if svc == root else float(rng.integers(30, 300))
            feats["anomalous_dependencies"] = 0.0 if svc == root else 1.0
            rows.append({**feats, "label": int(svc == root), "svc": f"s{svc}", "inc": inc})
    table = pd.DataFrame(rows)
    model = RootCauseModel({"n_estimators": 50}).fit(table[FEATURES], table["label"])
    test = table[table.inc == 0].set_index("svc")
    assert model.rank(test)[0].service == test.index[test["label"] == 1][0]
    model.save(tmp_path)
    loaded = RootCauseModel.load(tmp_path)
    assert np.allclose(loaded.scores(test), model.scores(test))
        # Each of the 13 importances is rounded to 4 decimals, so the total can be off by up to ~0.0007.
    assert abs(sum(loaded.feature_importance().values()) - 1) < 1e-3


def test_baselines_and_explanations():
    c = pd.DataFrame({f: [0.0, 0.0] for f in FEATURES}, index=["a", "b"])
    c.loc["a", "time_since_first_anomaly_s"], c.loc["b", "time_since_first_anomaly_s"] = 60, 0
    c.loc["a", "anomaly_score"], c.loc["b", "anomaly_score"] = 0.9, 0.6
    assert rank_by_earliest_anomaly(c) == ["b", "a"]
    assert rank_by_anomaly_score(c) == ["a", "b"]
    text = explain({**{f: 0.0 for f in FEATURES}, "latency_dev": 6.2},
                   {**{f: 0.0 for f in FEATURES}, "latency_dev": 1.5, "recent_deployment": -0.4})
    assert "latency deviated 6.2" in text and "Ranked down" in text
