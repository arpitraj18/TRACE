"""Sanity checks on the dataset split and the stored experimental results.

These guard against the most damaging mistakes in an ML thesis: data leakage
between train and test, and results files that do not match the methodology.
They are skipped when the dataset or results have not been generated yet.
"""
import json
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
SPLIT = ROOT / "data" / "processed" / "split.json"
SCENARIOS = ROOT / "data" / "processed" / "scenarios.json"
RESULTS = ROOT / "evaluation" / "results" / "evaluation_results.json"


@pytest.mark.skipif(not SPLIT.exists(), reason="dataset not generated")
def test_split_is_by_scenario_and_disjoint():
    split = json.loads(SPLIT.read_text())
    train, test, stress = set(split["train"]), set(split["test"]), set(split.get("stress", []))
    assert not train & test and not train & stress and not test & stress
    scenarios = json.loads(SCENARIOS.read_text())
    assert {s["scenario_id"] for s in scenarios} == train | test | stress
    types_test = {s["fault_type"] for s in scenarios if s["scenario_id"] in test}
    assert types_test >= {"cpu_spike", "service_crash", "none"}  # stratified: every type is tested


@pytest.mark.skipif(not RESULTS.exists(), reason="evaluation not run")
def test_results_are_well_formed_and_beat_random():
    r = json.loads(RESULTS.read_text())
    hold = r["root_cause"]["holdout"]
    for method in hold["methods"].values():
        for k in ("top1", "top3", "mrr"):
            assert 0 <= method[k] <= 1
        assert method["top1"] <= method["top3"]
    assert hold["methods"]["xgboost"]["top1"] > hold["random_expectation"]["top1"]
    for d in r["anomaly_detection"].values():
        assert 0 <= d["precision"] <= 1 and 0 <= d["recall"] <= 1
    assert r["dataset"]["test_scenarios"] > 0
