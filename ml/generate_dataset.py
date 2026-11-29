"""Generate the reproducible TRACE synthetic telemetry dataset.

Usage:
    python ml/generate_dataset.py                 # default: 6 repeats, seed 2026
    python ml/generate_dataset.py --repeats 2     # smaller/faster

Design:
  * 7 fault types x 6 services x `repeats` fault scenarios, plus normal-only scenarios.
  * Every scenario is a 45-minute window (90 samples of 30 s) with its own seed.
  * The fault starts at a random step between 35 and 45 (so 17+ minutes of normal
    baseline precede it), lasts 4-10 minutes, ramps up over 1-4 samples, and has random intensity 0.4-1.0.
  * Train/test split is BY SCENARIO (never by row), stratified by fault type.

Outputs (data/):
  raw/telemetry.csv.gz   raw/logs.csv.gz   raw/spans.csv.gz   raw/deployments.csv.gz
  processed/scenarios.json   processed/split.json   processed/dataset_summary.json
  sample/telemetry_sample.csv   sample/logs_sample.csv   sample/spans_sample.csv
  sample/ground_truth_sample.json
"""
from __future__ import annotations

import argparse
import json
import random
import time
from datetime import datetime, timedelta, timezone

import pandas as pd

from common import PROCESSED_DIR, RAW_DIR, SAMPLE_DIR, settings
from app.telemetry.simulator import DISTRACTOR_FAULTS, FAULT_TYPES, FaultSpec, simulate
from app.telemetry.topology import SERVICE_NAMES, propagation_hops

STEPS = 90
BASE_TIME = datetime(2026, 1, 5, tzinfo=timezone.utc)


def make_distractor(rng: random.Random, fault: FaultSpec, strong: bool) -> FaultSpec | None:
    """An unrelated local degradation on a service the real fault does not touch directly."""
    excluded = {fault.service, *propagation_hops(fault.service)}
    choices = [s for s in SERVICE_NAMES if s not in excluded]
    if not choices:
        return None
    lo, hi = (0.6, 1.0) if strong else (0.4, 0.8)
    return FaultSpec(
        fault_type=rng.choice(sorted(DISTRACTOR_FAULTS)), service=rng.choice(choices),
        start_step=max(1, fault.start_step + rng.randint(-4, 3)), duration_steps=rng.randint(4, 12),
        intensity=round(rng.uniform(lo, hi), 3), ramp_steps=rng.randint(1, 3),
    )


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--repeats", type=int, default=6, help="scenarios per (fault type, service) pair")
    parser.add_argument("--normal", type=int, default=36, help="number of normal-only scenarios")
    parser.add_argument("--seed", type=int, default=2026)
    parser.add_argument("--test-fraction", type=float, default=0.3)
    parser.add_argument("--distractor-fraction", type=float, default=0.3,
                        help="fraction of fault scenarios with a concurrent unrelated degradation")
    parser.add_argument("--stress-repeats", type=int, default=2,
                        help="stress-test scenarios per (fault, service): always with a strong distractor")
    args = parser.parse_args()

    step_seconds = settings().step_seconds
    rng = random.Random(args.seed)
    plans: list[dict] = []
    for fault_type in FAULT_TYPES:
        for service in SERVICE_NAMES:
            for r in range(args.repeats):
                plans.append({"fault_type": fault_type, "service": service, "repeat": r})
    for r in range(args.normal):
        plans.append({"fault_type": "none", "service": None, "repeat": r})
    for fault_type in FAULT_TYPES:
        for service in SERVICE_NAMES:
            for r in range(args.stress_repeats):
                plans.append({"fault_type": fault_type, "service": service, "repeat": r, "stress": True})

    telemetry, logs, spans, deployments, scenarios = [], [], [], [], []
    t0 = time.time()
    for idx, plan in enumerate(plans):
        sid = f"S{idx:04d}"
        seed = args.seed * 1000 + idx
        start = BASE_TIME + timedelta(hours=2 * idx)
        fault, distractor = None, None
        stress = plan.get("stress", False)
        if plan["fault_type"] != "none":
            fault = FaultSpec(
                fault_type=plan["fault_type"], service=plan["service"],
                start_step=rng.randint(35, 45), duration_steps=rng.randint(8, 20),
                intensity=round(rng.uniform(0.4, 1.0), 3), ramp_steps=rng.randint(1, 4),
            )
            if stress or rng.random() < args.distractor_fraction:
                distractor = make_distractor(rng, fault, strong=stress)
        res = simulate(start, STEPS, fault, seed=seed, step_seconds=step_seconds, distractor=distractor)
        for frame, sink in ((res.metrics, telemetry), (res.logs, logs), (res.spans, spans),
                            (res.deployments, deployments)):
            if not frame.empty:
                sink.append(frame.assign(scenario_id=sid))
        record = {"scenario_id": sid, "seed": seed, "stress_test": stress, "window_start": start.isoformat(),
                  "window_end": res.timestamps[-1].isoformat(), "steps": STEPS}
        if res.ground_truth:
            record.update(res.ground_truth)
        else:
            record.update({"fault_type": "none", "root_service": None, "affected_services": {}, "distractor": None})
        scenarios.append(record)
        if (idx + 1) % 50 == 0:
            print(f"  generated {idx + 1}/{len(plans)} scenarios ({time.time() - t0:.1f}s)")

    # ---- split by scenario, stratified by fault type -----------------------------
    # Stress-test scenarios form their own evaluation-only split (never used for training).
    split = {"train": [], "test": [], "stress": [s["scenario_id"] for s in scenarios if s["stress_test"]]}
    by_type: dict[str, list[str]] = {}
    for s in scenarios:
        if s["stress_test"]:
            continue
        by_type.setdefault(s["fault_type"], []).append(s["scenario_id"])
    split_rng = random.Random(args.seed + 1)
    for ft, ids in sorted(by_type.items()):
        ids = sorted(ids)
        split_rng.shuffle(ids)
        n_test = max(1, round(len(ids) * args.test_fraction))
        split["test"].extend(sorted(ids[:n_test]))
        split["train"].extend(sorted(ids[n_test:]))
    for s in scenarios:
        s["split"] = ("stress" if s["stress_test"] else
                      "test" if s["scenario_id"] in split["test"] else "train")

    RAW_DIR.mkdir(parents=True, exist_ok=True)
    PROCESSED_DIR.mkdir(parents=True, exist_ok=True)
    SAMPLE_DIR.mkdir(parents=True, exist_ok=True)
    tel = pd.concat(telemetry, ignore_index=True)
    lg = pd.concat(logs, ignore_index=True)
    sp = pd.concat(spans, ignore_index=True)
    dp = pd.concat(deployments, ignore_index=True) if deployments else pd.DataFrame(
        columns=["timestamp", "service", "version", "description", "scenario_id"])
    tel.to_csv(RAW_DIR / "telemetry.csv.gz", index=False)
    lg.to_csv(RAW_DIR / "logs.csv.gz", index=False)
    sp.to_csv(RAW_DIR / "spans.csv.gz", index=False)
    dp.to_csv(RAW_DIR / "deployments.csv.gz", index=False)
    (PROCESSED_DIR / "scenarios.json").write_text(json.dumps(scenarios, indent=1))
    (PROCESSED_DIR / "split.json").write_text(json.dumps(split, indent=1))

    # A small, human-readable sample: the first DB-exhaustion scenario on payment-service.
    sample = next(s for s in scenarios if s["fault_type"] == "db_connection_exhaustion"
                  and s["root_service"] == "payment-service" and not s["stress_test"])
    sid = sample["scenario_id"]
    tel[tel.scenario_id == sid].to_csv(SAMPLE_DIR / "telemetry_sample.csv", index=False)
    lg[lg.scenario_id == sid].to_csv(SAMPLE_DIR / "logs_sample.csv", index=False)
    sp[sp.scenario_id == sid].head(300).to_csv(SAMPLE_DIR / "spans_sample.csv", index=False)
    (SAMPLE_DIR / "ground_truth_sample.json").write_text(json.dumps(sample, indent=2))

    summary = {
        "seed": args.seed, "repeats": args.repeats, "step_seconds": step_seconds, "steps_per_scenario": STEPS,
        "scenarios_total": len(scenarios),
        "fault_scenarios": sum(1 for s in scenarios if s["fault_type"] != "none"),
        "normal_scenarios": sum(1 for s in scenarios if s["fault_type"] == "none"),
        "train_scenarios": len(split["train"]), "test_scenarios": len(split["test"]),
        "stress_test_scenarios": len(split["stress"]),
        "scenarios_with_distractor": sum(1 for s in scenarios if s.get("distractor")),
        "telemetry_rows": int(len(tel)), "log_rows": int(len(lg)), "span_rows": int(len(sp)),
        "deployment_rows": int(len(dp)),
        "ground_truth_anomalous_rows": int(tel["gt_anomaly"].sum()),
        "anomalous_row_fraction": round(float(tel["gt_anomaly"].mean()), 4),
        "scenarios_per_fault_type_excluding_stress": {ft: len(ids) for ft, ids in sorted(by_type.items())},
        "generation_seconds": round(time.time() - t0, 1),
    }
    (PROCESSED_DIR / "dataset_summary.json").write_text(json.dumps(summary, indent=2))
    print(json.dumps(summary, indent=2))


if __name__ == "__main__":
    main()
