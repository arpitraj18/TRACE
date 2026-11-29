"""Statistical and Isolation Forest detectors."""
from datetime import datetime, timezone

import numpy as np

from app.ml.anomaly_detection.isolation_forest import IsolationForestDetector
from app.ml.anomaly_detection.statistical import detect_statistical
from app.telemetry.simulator import FaultSpec, simulate

T0 = datetime(2026, 1, 1, tzinfo=timezone.utc)


def test_statistical_flags_injected_fault_but_rarely_normal_data():
    r = simulate(T0, 80, FaultSpec("http_500_spike", "catalog-service", 40, 12, 1.0), seed=4,
                 with_noise_events=False)
    scores = detect_statistical(r.metrics, window=20, threshold=3.5)
    flagged = r.metrics[scores["stat_flag"]]
    assert "catalog-service" in set(flagged["service"])
    before = scores[r.metrics["timestamp"] < r.timestamps[38]]
    assert before["stat_flag"].mean() < 0.05
    top = scores.loc[flagged[flagged.service == "catalog-service"].index, "stat_top_metric"]
    assert (top == "error_rate").mean() > 0.5  # explanation points at the right metric


def test_statistical_needs_history_before_flagging():
    r = simulate(T0, 5, None, seed=1)
    scores = detect_statistical(r.metrics, window=20, threshold=3.5, min_history=8)
    assert not scores["stat_flag"].any()


def test_isolation_forest_scores_faults_higher_and_round_trips(tmp_path):
    normal = simulate(T0, 200, None, seed=10).metrics
    det = IsolationForestDetector(n_estimators=100).fit(normal)
    faulty = simulate(T0, 60, FaultSpec("service_crash", "auth-service", 30, 15, 1.0), seed=11).metrics
    s = det.score(faulty)
    in_fault = faulty["gt_role"] == "root"
    assert s.loc[in_fault, "if_score"].mean() > s.loc[~faulty["gt_anomaly"], "if_score"].mean()
    assert s.loc[in_fault, "if_flag"].mean() > 0.5
    path = tmp_path / "if.joblib"
    det.save(path)
    loaded = IsolationForestDetector.load(path)
    assert np.allclose(loaded.score(faulty)["if_score"], s["if_score"])
    assert loaded.threshold == det.threshold


def test_unknown_service_is_not_scored():
    normal = simulate(T0, 100, None, seed=10).metrics
    det = IsolationForestDetector(n_estimators=50).fit(normal[normal.service != "auth-service"])
    s = det.score(normal)
    assert (s.loc[normal.service == "auth-service", "if_flag"] == False).all()  # noqa: E712
