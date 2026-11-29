"""Incident correlation rules."""
from datetime import datetime, timedelta, timezone

import pandas as pd

from app.ml.correlation import correlate, log_signature

T0 = datetime(2026, 1, 1, tzinfo=timezone.utc)
DEPS = {"order-service": ["payment-service", "auth-service"], "payment-service": ["auth-service"],
        "auth-service": [], "catalog-service": ["inventory-service"], "inventory-service": [],
        "notification-service": []}


def anomalies(rows):
    return pd.DataFrame([{"anomaly_id": i, "service": s, "timestamp": T0 + timedelta(seconds=t), "score": 0.7,
                          "top_metric": "latency_ms", "error_rate": 1.0, "trace_ids": set(tr), "signature": sig}
                         for i, (s, t, tr, sig) in enumerate(rows)])


def test_dependent_services_close_in_time_form_one_incident():
    inc = correlate(anomalies([("payment-service", 0, [], ""), ("payment-service", 30, [], ""),
                               ("order-service", 60, [], "")]), DEPS, max_gap_seconds=120)
    assert len(inc) == 1
    assert inc[0].service_names == ["payment-service", "order-service"]
    assert inc[0].link_reasons["dependency"] == 1


def test_far_apart_anomalies_form_separate_incidents():
    inc = correlate(anomalies([("auth-service", 0, [], ""), ("auth-service", 30, [], ""),
                               ("auth-service", 3600, [], ""), ("auth-service", 3630, [], "")]), DEPS)
    assert len(inc) == 2


def test_single_anomaly_is_treated_as_noise():
    assert correlate(anomalies([("auth-service", 0, [], "")]), DEPS) == []


def test_unrelated_services_need_trace_or_signature_link():
    unrelated = anomalies([("notification-service", 0, [], ""), ("notification-service", 30, [], ""),
                           ("catalog-service", 40, [], ""), ("catalog-service", 60, [], "")])
    assert len(correlate(unrelated, DEPS)) == 2
    linked = anomalies([("notification-service", 0, ["t1"], ""), ("notification-service", 30, [], ""),
                        ("catalog-service", 40, ["t1"], ""), ("catalog-service", 60, [], "")])
    inc = correlate(linked, DEPS)
    assert len(inc) == 1 and inc[0].link_reasons["shared_trace"] == 1


def test_log_signature_removes_variable_parts():
    a = log_signature("Timeout acquiring DB connection from pool (size=50, waiting=129)")
    b = log_signature("Timeout acquiring DB connection from pool (size=50, waiting=77)")
    assert a == b


def test_severity_rules():
    rows = [(s, t, [], "") for s in ["order-service", "payment-service", "auth-service", "catalog-service"]
            for t in (0, 30)]
    df = anomalies(rows)
    df.loc[df.service == "catalog-service", "trace_ids"] = [{"x"}, {"x"}]
    df.loc[df.service == "order-service", "trace_ids"] = [{"x"}, set()]
    inc = correlate(df, DEPS)
    assert inc[0].severity == "critical"  # 4 services
