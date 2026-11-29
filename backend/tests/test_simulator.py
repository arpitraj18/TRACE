"""Telemetry simulator: reproducibility, ground truth, fault effects and propagation."""
from datetime import datetime, timezone

import pytest

from app.telemetry.simulator import FAULT_TYPES, FaultSpec, simulate
from app.telemetry.topology import SERVICES, propagation_hops, transitive_dependents

T0 = datetime(2026, 1, 1, tzinfo=timezone.utc)


def test_same_seed_gives_identical_output():
    f = FaultSpec("cpu_spike", "auth-service", 20, 8, 0.8)
    a, b = simulate(T0, 40, f, seed=7), simulate(T0, 40, f, seed=7)
    assert a.metrics.equals(b.metrics)
    assert a.spans["trace_id"].tolist() == b.spans["trace_id"].tolist()


def test_normal_run_has_no_ground_truth_or_labels():
    r = simulate(T0, 30, None, seed=1)
    assert r.ground_truth is None
    assert not r.metrics["gt_anomaly"].any()
    assert len(r.metrics) == 30 * len(SERVICES)


def test_db_exhaustion_saturates_pool_and_propagates_to_caller():
    r = simulate(T0, 60, FaultSpec("db_connection_exhaustion", "payment-service", 25, 12, 1.0), seed=3)
    m = r.metrics
    pay = m[m.service == "payment-service"]
    assert pay["db_connections"].max() >= SERVICES["payment-service"].db_pool_max - 1
    gt = r.ground_truth
    assert gt["root_service"] == "payment-service"
    assert "order-service" in gt["affected_services"]  # order-service calls payment-service
    order = m[m.service == "order-service"]
    assert order.iloc[30:37]["latency_ms"].mean() > order.iloc[:20]["latency_ms"].mean() * 1.5
    assert any("connection" in msg.lower() for msg in r.logs[r.logs.service == "payment-service"]["message"])


@pytest.mark.parametrize("fault_type", list(FAULT_TYPES))
def test_every_fault_type_labels_its_root_service(fault_type):
    r = simulate(T0, 50, FaultSpec(fault_type, "inventory-service", 20, 10, 0.9), seed=5)
    labelled = r.metrics[r.metrics.gt_role == "root"]["service"].unique().tolist()
    assert labelled == ["inventory-service"]


def test_spans_form_valid_trees():
    r = simulate(T0, 10, None, seed=2)
    for _, spans in r.spans.groupby("trace_id"):
        ids = set(spans["span_id"])
        roots = spans[spans["parent_span_id"].isna()]
        assert len(roots) == 1
        assert spans["parent_span_id"].dropna().isin(ids).all()


def test_propagation_follows_callers():
    assert propagation_hops("auth-service") == {"payment-service": 1, "order-service": 1}
    assert transitive_dependents("inventory-service") == {"catalog-service", "order-service"}


def test_invalid_fault_specs_are_rejected():
    with pytest.raises(ValueError):
        FaultSpec("meteor_strike", "auth-service", 1, 1)
    with pytest.raises(ValueError):
        FaultSpec("cpu_spike", "unknown-service", 1, 1)
    with pytest.raises(ValueError):
        FaultSpec("cpu_spike", "auth-service", 1, 1, intensity=3)
