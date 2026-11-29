"""Evaluate every ML component on the held-out TEST scenarios and write results + charts.

Usage:  python ml/evaluate.py

Experiments
  E1  Anomaly detection: statistical z-score vs Isolation Forest
      (row-level precision/recall/F1, scenario detection rate, detection delay,
       false alarms on normal-only scenarios).
  E2  Incident correlation quality (fragmentation, root coverage, purity,
      false incidents on normal-only scenarios).
  E3  Root-cause ranking on the test split: XGBoost vs baselines
      (Top-1, Top-3, MRR; service-level precision/recall/F1 for XGBoost).
  E4  5-fold cross-validation grouped by scenario (variance of E3).
  E5  Leave-one-fault-type-out: can the model rank root causes for a fault
      type it never saw during training?
  E6  Stress test: scenarios that ALL contain a strong, concurrent, unrelated
      degradation on another service (never used for training).

Every number written by this script comes from actually running the models.
Outputs: evaluation/results/evaluation_results.json, evaluation/results/results.md,
         evaluation/charts/*.png
"""
from __future__ import annotations

import json
import time
from collections import defaultdict
from datetime import datetime, timezone

import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt  # noqa: E402
import numpy as np  # noqa: E402
import pandas as pd  # noqa: E402
from sklearn.model_selection import GroupKFold  # noqa: E402

from common import (  # noqa: E402
    ARTIFACTS_DIR, CHARTS_DIR, DEPENDENCIES, PROCESSED_DIR, RESULTS_DIR, fault_window, load_dataset,
    match_incident, scenario_features, settings,
)
from app.ml.anomaly_detection.isolation_forest import IsolationForestDetector  # noqa: E402
from app.ml.evaluation.metrics import (  # noqa: E402
    mean_reciprocal_rank, precision_recall_f1, random_ranking_expectation, rank_of, topk_accuracy,
)
from app.ml.pipeline import detect_incidents, score_metrics  # noqa: E402
from app.ml.root_cause.features import FEATURES  # noqa: E402
from app.ml.root_cause.model import (  # noqa: E402
    RootCauseModel, rank_by_anomaly_score, rank_by_earliest_anomaly,
)

# GitHub-dark-inspired chart palette (matches the frontend).
COLORS = {"bg": "#0d1117", "fg": "#e6edf3", "muted": "#8b949e", "grid": "#30363d",
          "blue": "#2f81f7", "green": "#3fb950", "orange": "#d29922", "red": "#f85149",
          "purple": "#a371f7", "gray": "#6e7681"}
METHODS = {"statistical": "stat_flag", "isolation_forest": "if_flag"}
METHOD_LABELS = {"statistical": "Statistical z-score", "isolation_forest": "Isolation Forest"}


def style_axes(ax, title: str) -> None:
    ax.set_facecolor(COLORS["bg"])
    ax.set_title(title, color=COLORS["fg"], fontsize=11, loc="left", pad=10)
    ax.tick_params(colors=COLORS["muted"], labelsize=9)
    for spine in ax.spines.values():
        spine.set_color(COLORS["grid"])
    ax.grid(axis="y", color=COLORS["grid"], linewidth=0.6)
    ax.set_axisbelow(True)


def new_figure(width=8, height=4.2):
    fig, ax = plt.subplots(figsize=(width, height), dpi=130)
    fig.patch.set_facecolor(COLORS["bg"])
    return fig, ax


def save(fig, name: str) -> str:
    CHARTS_DIR.mkdir(parents=True, exist_ok=True)
    path = CHARTS_DIR / name
    fig.tight_layout()
    fig.savefig(path, facecolor=fig.get_facecolor())
    plt.close(fig)
    return f"evaluation/charts/{name}"


def r(x: float, n: int = 4) -> float:
    return round(float(x), n)


# ---------------------------------------------------------------------------------
# E1 + E2: detection and correlation
# ---------------------------------------------------------------------------------
def evaluate_detection(ds, detector) -> tuple[dict, dict, dict]:
    s = settings()
    test_ids = ds.split["test"]
    counts = {m: defaultdict(int) for m in METHODS}
    by_fault = {m: defaultdict(lambda: [0, 0]) for m in METHODS}  # [tp, positives]
    delays = {m: [] for m in METHODS}
    detected = {m: 0 for m in METHODS}
    normal_alarm_rows = {m: 0 for m in METHODS}
    normal_hours = 0.0
    corr = {m: defaultdict(list) for m in METHODS}
    false_incidents = {m: 0 for m in METHODS}
    example = None
    n_fault = 0

    for sid in test_ids:
        scn = ds.scenario(sid)
        metrics, logs, spans, _ = ds.frames(sid)
        scores = score_metrics(metrics, detector, s.statistical_window, s.statistical_threshold)
        truth = metrics["gt_anomaly"].astype(bool).to_numpy()
        is_normal = scn["fault_type"] == "none"
        hours = len(metrics["timestamp"].unique()) * s.step_seconds / 3600
        if is_normal:
            normal_hours += hours
        else:
            n_fault += 1
        for method, col in METHODS.items():
            flag = scores[col].to_numpy()
            counts[method]["tp"] += int((flag & truth).sum())
            counts[method]["fp"] += int((flag & ~truth).sum())
            counts[method]["fn"] += int((~flag & truth).sum())
            incidents = detect_incidents(metrics, scores, logs, spans, DEPENDENCIES, method, s.step_seconds)
            if is_normal:
                normal_alarm_rows[method] += int(flag.sum())
                false_incidents[method] += len(incidents)
                continue
            ft = scn["fault_type"]
            by_fault[method][ft][0] += int((flag & truth).sum())
            by_fault[method][ft][1] += int(truth.sum())
            hit = metrics[flag & truth]
            if not hit.empty:
                detected[method] += 1
                delays[method].append((hit["timestamp"].min() - pd.Timestamp(scn["fault_start"])).total_seconds())
            # --- correlation quality ---
            start, end = fault_window(scn)
            end = end + pd.Timedelta(seconds=3 * s.step_seconds)
            overlapping = [i for i in incidents if i.start_time <= end and i.end_time >= start]
            corr[method]["incidents_per_fault"].append(len(overlapping))
            corr[method]["unrelated_incidents"].append(len(incidents) - len(overlapping))
            inc = match_incident(incidents, scn, s.step_seconds)
            truth_services = {scn["root_service"], *scn["affected_services"].keys()}
            if inc is None:
                corr[method]["root_included"].append(0)
                continue
            names = set(inc.service_names)
            corr[method]["root_included"].append(int(scn["root_service"] in names))
            corr[method]["coverage"].append(len(names & truth_services) / len(truth_services))
            corr[method]["purity"].append(len(names & truth_services) / len(names))
        if example is None and scn["fault_type"] == "db_connection_exhaustion":
            example = (sid, metrics, scores, scn)

    detection = {}
    for method in METHODS:
        prf = precision_recall_f1(counts[method]["tp"], counts[method]["fp"], counts[method]["fn"])
        detection[method] = {
            "label": METHOD_LABELS[method],
            **{k: r(v) for k, v in prf.items()},
            "tp": counts[method]["tp"], "fp": counts[method]["fp"], "fn": counts[method]["fn"],
            "scenario_detection_rate": r(detected[method] / n_fault),
            "mean_detection_delay_s": r(np.mean(delays[method]), 1) if delays[method] else None,
            "median_detection_delay_s": r(np.median(delays[method]), 1) if delays[method] else None,
            "false_alarm_rows_per_hour_normal": r(normal_alarm_rows[method] / max(normal_hours, 1e-9), 2),
            "recall_by_fault_type": {ft: r(tp / pos) if pos else None for ft, (tp, pos) in sorted(by_fault[method].items())},
        }
    correlation = {}
    for method in METHODS:
        c = corr[method]
        correlation[method] = {
            "label": METHOD_LABELS[method],
            "faults_with_matching_incident": r(np.mean([x > 0 for x in c["incidents_per_fault"]])),
            "mean_incidents_per_fault": r(np.mean(c["incidents_per_fault"]), 3),
            "fragmented_faults_fraction": r(np.mean([x > 1 for x in c["incidents_per_fault"]])),
            "root_service_included": r(np.mean(c["root_included"])),
            "mean_service_coverage": r(np.mean(c["coverage"])) if c["coverage"] else None,
            "mean_service_purity": r(np.mean(c["purity"])) if c["purity"] else None,
            "unrelated_incidents_in_fault_windows_per_scenario": r(np.mean(c["unrelated_incidents"]), 3),
            "false_incidents_per_hour_normal": r(false_incidents[method] / max(normal_hours, 1e-9), 3),
        }
    meta = {"test_fault_scenarios": n_fault, "normal_test_hours": r(normal_hours, 2), "example": example}
    return detection, correlation, meta


# ---------------------------------------------------------------------------------
# E3-E5: root cause
# ---------------------------------------------------------------------------------
def collect_features(ds, ids, detector, method) -> tuple[pd.DataFrame, int]:
    tables, missed = [], 0
    for sid in ids:
        scn = ds.scenario(sid)
        if scn["fault_type"] == "none":
            continue
        feats, _, _ = scenario_features(ds, sid, detector, method)
        if feats is None:
            missed += 1
        else:
            tables.append(feats.assign(has_distractor=bool(scn.get("distractor"))))
    return pd.concat(tables), missed


def ranking_metrics(table: pd.DataFrame, model: RootCauseModel | None) -> dict:
    ranks = defaultdict(list)
    per_fault = defaultdict(lambda: defaultdict(list))
    tp = fp = fn = 0
    rank_details = []
    for sid, grp in table.groupby("scenario_id", sort=True):
        cand = grp[FEATURES]
        root = grp.index[grp["label"] == 1][0]
        ft = grp["fault_type"].iloc[0]
        rankings = {
            "earliest_anomaly": rank_by_earliest_anomaly(cand),
            "highest_anomaly_score": rank_by_anomaly_score(cand),
        }
        if model is not None:
            ranked = model.rank(cand)
            rankings["xgboost"] = [c.service for c in ranked]
            pred_pos = {c.service for c in ranked if c.score >= 0.5}
            tp += int(root in pred_pos)
            fn += int(root not in pred_pos)
            fp += len(pred_pos - {root})
            rank_details.append({"scenario_id": sid, "fault_type": ft, "root": root,
                                 "xgboost_rank": rank_of(root, rankings["xgboost"]),
                                 "top1": rankings["xgboost"][0]})
        for name, order in rankings.items():
            rk = rank_of(root, order)
            ranks[name].append(rk)
            per_fault[name][ft].append(rk)
    n_candidates = int(table.groupby("scenario_id").size().median())
    out = {"incidents": int(table["scenario_id"].nunique()), "candidates_per_incident": n_candidates,
           "methods": {}, "random_expectation": {k: r(v) for k, v in random_ranking_expectation(n_candidates).items()}}
    for name, rks in ranks.items():
        out["methods"][name] = {
            "top1": r(topk_accuracy(rks, 1)), "top3": r(topk_accuracy(rks, 3)),
            "mrr": r(mean_reciprocal_rank(rks)),
            "top1_by_fault_type": {ft: r(topk_accuracy(v, 1)) for ft, v in sorted(per_fault[name].items())},
        }
    if model is not None:
        out["xgboost_classification_at_0_5"] = {k: r(v) for k, v in precision_recall_f1(tp, fp, fn).items()}
        out["rank_details"] = rank_details
    return out


def cross_validate(table: pd.DataFrame, folds: int = 5) -> dict:
    groups = table["scenario_id"].to_numpy()
    gkf = GroupKFold(n_splits=folds)
    fold_results = []
    for i, (tr, te) in enumerate(gkf.split(table, table["label"], groups)):
        model = RootCauseModel().fit(table.iloc[tr][FEATURES], table.iloc[tr]["label"])
        m = ranking_metrics(table.iloc[te], model)["methods"]
        fold_results.append({"fold": i + 1, **{f"{k}_{name}": v[k] for name, v in m.items()
                                               for k in ("top1", "top3", "mrr")}})
    df = pd.DataFrame(fold_results)
    summary = {}
    for col in df.columns:
        if col == "fold":
            continue
        summary[col] = {"mean": r(df[col].mean()), "std": r(df[col].std(ddof=1))}
    return {"folds": folds, "per_fold": fold_results, "summary": summary}


def leave_one_fault_out(table: pd.DataFrame) -> dict:
    results = {}
    for ft in sorted(table["fault_type"].unique()):
        train = table[table["fault_type"] != ft]
        test = table[table["fault_type"] == ft]
        model = RootCauseModel().fit(train[FEATURES], train["label"])
        m = ranking_metrics(test, model)["methods"]
        results[ft] = {name: {k: v[k] for k in ("top1", "top3", "mrr")} for name, v in m.items()}
    return results


# ---------------------------------------------------------------------------------
# Charts
# ---------------------------------------------------------------------------------
def charts(detection, correlation, rca, cv, lofo, importance, example, stress) -> list[str]:
    out = []
    # 1. detection comparison
    fig, ax = new_figure()
    style_axes(ax, "E1  Anomaly detection on test scenarios (row level)")
    metrics = ["precision", "recall", "f1"]
    x = np.arange(len(metrics))
    for i, (method, color) in enumerate([("statistical", COLORS["orange"]), ("isolation_forest", COLORS["blue"])]):
        vals = [detection[method][m] for m in metrics]
        bars = ax.bar(x + (i - 0.5) * 0.36, vals, 0.34, color=color, label=METHOD_LABELS[method])
        ax.bar_label(bars, fmt="%.3f", color=COLORS["fg"], fontsize=8, padding=2)
    ax.set_xticks(x, ["Precision", "Recall", "F1"])
    ax.set_ylim(0, 1.1)
    ax.legend(facecolor=COLORS["bg"], edgecolor=COLORS["grid"], labelcolor=COLORS["fg"], fontsize=8)
    out.append(save(fig, "e1_detection_comparison.png"))

    # 2. recall by fault type
    fig, ax = new_figure(9, 4.2)
    style_axes(ax, "E1  Detection recall by fault type")
    fts = list(detection["statistical"]["recall_by_fault_type"])
    x = np.arange(len(fts))
    for i, (method, color) in enumerate([("statistical", COLORS["orange"]), ("isolation_forest", COLORS["blue"])]):
        vals = [detection[method]["recall_by_fault_type"][f] or 0 for f in fts]
        ax.bar(x + (i - 0.5) * 0.36, vals, 0.34, color=color, label=METHOD_LABELS[method])
    ax.set_xticks(x, [f.replace("_", "\n") for f in fts], fontsize=8)
    ax.set_ylim(0, 1.05)
    ax.legend(facecolor=COLORS["bg"], edgecolor=COLORS["grid"], labelcolor=COLORS["fg"], fontsize=8)
    out.append(save(fig, "e1_recall_by_fault_type.png"))

    # 3. RCA comparison
    fig, ax = new_figure()
    style_axes(ax, "E3  Root-cause ranking on test incidents")
    names = [("random_expectation", "Random (expected)", COLORS["gray"]),
             ("highest_anomaly_score", "Highest anomaly score", COLORS["orange"]),
             ("earliest_anomaly", "Earliest anomaly", COLORS["purple"]),
             ("xgboost", "XGBoost", COLORS["blue"])]
    keys = ["top1", "top3", "mrr"]
    x = np.arange(len(keys))
    for i, (key, label, color) in enumerate(names):
        src = rca["random_expectation"] if key == "random_expectation" else rca["methods"][key]
        bars = ax.bar(x + (i - 1.5) * 0.2, [src[k] for k in keys], 0.19, color=color, label=label)
        ax.bar_label(bars, fmt="%.2f", color=COLORS["fg"], fontsize=7, padding=2)
    ax.set_xticks(x, ["Top-1 accuracy", "Top-3 accuracy", "MRR"])
    ax.set_ylim(0, 1.15)
    ax.legend(facecolor=COLORS["bg"], edgecolor=COLORS["grid"], labelcolor=COLORS["fg"], fontsize=8, ncol=2)
    out.append(save(fig, "e3_rca_comparison.png"))

    # 4. RCA top-1 by fault type
    fig, ax = new_figure(9, 4.2)
    style_axes(ax, "E3  Top-1 accuracy by fault type (test split)")
    fts = list(rca["methods"]["xgboost"]["top1_by_fault_type"])
    x = np.arange(len(fts))
    for i, (key, label, color) in enumerate(names[1:]):
        vals = [rca["methods"][key]["top1_by_fault_type"][f] for f in fts]
        ax.bar(x + (i - 1) * 0.26, vals, 0.25, color=color, label=label)
    ax.set_xticks(x, [f.replace("_", "\n") for f in fts], fontsize=8)
    ax.set_ylim(0, 1.1)
    ax.legend(facecolor=COLORS["bg"], edgecolor=COLORS["grid"], labelcolor=COLORS["fg"], fontsize=8)
    out.append(save(fig, "e3_top1_by_fault_type.png"))

    # 5. feature importance
    fig, ax = new_figure(8, 4.6)
    items = sorted(importance.items(), key=lambda kv: kv[1])
    ax.barh([k for k, _ in items], [v for _, v in items], color=COLORS["blue"])
    style_axes(ax, "XGBoost feature importance (share of total gain)")
    ax.grid(axis="x", color=COLORS["grid"], linewidth=0.6)
    ax.grid(axis="y", visible=False)
    out.append(save(fig, "xgboost_feature_importance.png"))

    # 6. leave-one-fault-type-out
    fig, ax = new_figure(9, 4.2)
    style_axes(ax, "E5  Top-1 accuracy on a fault type unseen during training")
    fts = list(lofo)
    x = np.arange(len(fts))
    for i, (key, label, color) in enumerate(names[1:]):
        ax.bar(x + (i - 1) * 0.26, [lofo[f][key]["top1"] for f in fts], 0.25, color=color, label=label)
    ax.set_xticks(x, [f.replace("_", "\n") for f in fts], fontsize=8)
    ax.set_ylim(0, 1.1)
    ax.legend(facecolor=COLORS["bg"], edgecolor=COLORS["grid"], labelcolor=COLORS["fg"], fontsize=8)
    out.append(save(fig, "e5_leave_one_fault_type_out.png"))

    # 7. stress test
    fig, ax = new_figure()
    style_axes(ax, "E6  Stress test: concurrent unrelated degradation (Top-1 / MRR)")
    groups = [("Standard test", rca["methods"]), ("Stress test", stress["methods"])]
    x = np.arange(len(groups))
    for i, (key, label, color) in enumerate(names[1:]):
        bars = ax.bar(x + (i - 1) * 0.26, [g[1][key]["top1"] for g in groups], 0.25, color=color, label=label)
        ax.bar_label(bars, fmt="%.2f", color=COLORS["fg"], fontsize=8, padding=2)
    ax.set_xticks(x, [g[0] for g in groups])
    ax.set_ylim(0, 1.15)
    ax.set_ylabel("Top-1 accuracy", color=COLORS["muted"])
    ax.legend(facecolor=COLORS["bg"], edgecolor=COLORS["grid"], labelcolor=COLORS["fg"], fontsize=8)
    out.append(save(fig, "e6_stress_test.png"))

    # 8. example incident
    if example:
        sid, metrics, scores, scn = example
        fig, axes = plt.subplots(2, 1, figsize=(9, 5.4), dpi=130, sharex=True)
        fig.patch.set_facecolor(COLORS["bg"])
        root = scn["root_service"]
        callers = [s for s, v in scn["affected_services"].items() if v["role"] == "caller"][:1]
        for ax, metric, title in ((axes[0], "latency_ms", "Latency (ms)"),
                                  (axes[1], "db_connections", "DB connections")):
            style_axes(ax, f"{sid}: {scn['fault_type']} on {root}  |  {title}")
            for svc, color in [(root, COLORS["red"]), *[(c, COLORS["blue"]) for c in callers]]:
                d = metrics[metrics["service"] == svc]
                ax.plot(d["timestamp"], d[metric], color=color, linewidth=1.3, label=svc)
                flagged = d[scores.loc[d.index, "if_flag"]]
                ax.scatter(flagged["timestamp"], flagged[metric], s=10, color=COLORS["orange"], zorder=3)
            ax.axvspan(pd.Timestamp(scn["fault_start"]), pd.Timestamp(scn["fault_end"]),
                       color=COLORS["red"], alpha=0.12, label="injected fault")
            ax.legend(facecolor=COLORS["bg"], edgecolor=COLORS["grid"], labelcolor=COLORS["fg"], fontsize=7)
        axes[1].tick_params(axis="x", labelrotation=0)
        out.append(save(fig, "example_incident_timeline.png"))
    return out


def markdown(results: dict) -> str:
    d, c, rca = results["anomaly_detection"], results["correlation"], results["root_cause"]["holdout"]
    lines = [
        "# TRACE evaluation results", "",
        f"Generated {results['generated_at']} by `python ml/evaluate.py`. All numbers come from running the models "
        f"on the held-out test split of the synthetic TRACE dataset (seed {results['dataset']['seed']}).", "",
        "## E1 Anomaly detection (row level, test split)", "",
        "| Method | Precision | Recall | F1 | Scenario detection rate | Median delay (s) | False-alarm rows/hour (normal) |",
        "|---|---|---|---|---|---|---|",
    ]
    for m in d.values():
        lines.append(f"| {m['label']} | {m['precision']:.3f} | {m['recall']:.3f} | {m['f1']:.3f} | "
                     f"{m['scenario_detection_rate']:.3f} | {m['median_detection_delay_s']} | "
                     f"{m['false_alarm_rows_per_hour_normal']} |")
    lines += ["", "## E2 Incident correlation (test split)", "",
              "| Detector feeding correlation | Faults matched | Mean incidents per fault | Fragmented | Root included | Coverage | Purity | False incidents/hour (normal) |",
              "|---|---|---|---|---|---|---|---|"]
    for m in c.values():
        lines.append(f"| {m['label']} | {m['faults_with_matching_incident']:.3f} | {m['mean_incidents_per_fault']:.2f} | "
                     f"{m['fragmented_faults_fraction']:.3f} | {m['root_service_included']:.3f} | "
                     f"{m['mean_service_coverage']:.3f} | {m['mean_service_purity']:.3f} | "
                     f"{m['false_incidents_per_hour_normal']:.3f} |")
    lines += ["", f"## E3 Root-cause ranking (test split, {rca['incidents']} incidents, "
                  f"{rca['candidates_per_incident']} candidates each)", "",
              "| Method | Top-1 | Top-3 | MRR |", "|---|---|---|---|",
              f"| Random (analytical expectation) | {rca['random_expectation']['top1']:.3f} | "
              f"{rca['random_expectation']['top3']:.3f} | {rca['random_expectation']['mrr']:.3f} |"]
    labels = {"highest_anomaly_score": "Highest anomaly score", "earliest_anomaly": "Earliest anomaly",
              "xgboost": "XGBoost"}
    for key, label in labels.items():
        m = rca["methods"][key]
        lines.append(f"| {label} | {m['top1']:.3f} | {m['top3']:.3f} | {m['mrr']:.3f} |")
    cls = rca.get("xgboost_classification_at_0_5", {})
    if cls:
        lines += ["", f"XGBoost as a binary classifier at threshold 0.5 (service level): precision "
                      f"{cls['precision']:.3f}, recall {cls['recall']:.3f}, F1 {cls['f1']:.3f}."]
    cv = results["root_cause"]["cross_validation"]["summary"]
    lines += ["", "## E4 5-fold cross-validation grouped by scenario (all fault scenarios)", "",
              "| Method | Top-1 mean ± std | MRR mean ± std |", "|---|---|---|"]
    for key, label in labels.items():
        lines.append(f"| {label} | {cv[f'top1_{key}']['mean']:.3f} ± {cv[f'top1_{key}']['std']:.3f} | "
                     f"{cv[f'mrr_{key}']['mean']:.3f} ± {cv[f'mrr_{key}']['std']:.3f} |")
    lines += ["", "## E5 Leave-one-fault-type-out (Top-1)", "",
              "| Held-out fault type | Highest score | Earliest anomaly | XGBoost |", "|---|---|---|---|"]
    for ft, v in results["root_cause"]["leave_one_fault_type_out"].items():
        lines.append(f"| {ft} | {v['highest_anomaly_score']['top1']:.3f} | {v['earliest_anomaly']['top1']:.3f} | "
                     f"{v['xgboost']['top1']:.3f} |")
    st = results["root_cause"]["stress_test"]
    lines += ["", f"## E6 Stress test ({st['incidents']} incidents, every one with a strong concurrent "
                  "unrelated degradation; model trained only on the standard training split)", "",
              "| Method | Top-1 | Top-3 | MRR |", "|---|---|---|---|"]
    for key, label in labels.items():
        m = st["methods"][key]
        lines.append(f"| {label} | {m['top1']:.3f} | {m['top3']:.3f} | {m['mrr']:.3f} |")
    sub = rca["subsets"]
    if sub.get("with_distractor"):
        lines += ["", f"Standard test split broken down: {sub['incidents_with_distractor']} incidents contain a "
                      "concurrent distractor.", "", "| Method | Top-1 without distractor | Top-1 with distractor |",
                  "|---|---|---|"]
        for key, label in labels.items():
            lines.append(f"| {label} | {sub['without_distractor'][key]['top1']:.3f} | "
                         f"{sub['with_distractor'][key]['top1']:.3f} |")
    lines += ["", "## Charts", ""] + [f"![{p}](../../{p})" for p in results["charts"]]
    return "\n".join(lines) + "\n"


def main() -> None:
    t0 = time.time()
    ds = load_dataset()
    s = settings()
    detector = IsolationForestDetector.load(ARTIFACTS_DIR / "isolation_forest.joblib")
    model = RootCauseModel.load(ARTIFACTS_DIR)
    method = model.metadata.get("detection_method", s.detection_method)

    print("E1/E2  detection and correlation ...")
    detection, correlation, meta = evaluate_detection(ds, detector)
    print("E3     root-cause ranking on test split ...")
    test_table, test_missed = collect_features(ds, ds.split["test"], detector, method)
    holdout = ranking_metrics(test_table, model)
    holdout["test_fault_scenarios_without_detected_incident"] = test_missed
    with_d = test_table[test_table["has_distractor"]]
    without_d = test_table[~test_table["has_distractor"]]
    holdout["subsets"] = {
        "with_distractor": {k: v for k, v in ranking_metrics(with_d, model)["methods"].items()} if len(with_d) else {},
        "without_distractor": {k: v for k, v in ranking_metrics(without_d, model)["methods"].items()},
        "incidents_with_distractor": int(with_d["scenario_id"].nunique()),
    }
    print("E4/E5  cross-validation and leave-one-fault-type-out ...")
    all_ids = ds.split["train"] + ds.split["test"]  # stress scenarios are evaluation-only
    full_table, _ = collect_features(ds, all_ids, detector, method)
    cv = cross_validate(full_table)
    lofo = leave_one_fault_out(full_table)
    print("E6     stress test ...")
    stress_table, stress_missed = collect_features(ds, ds.split.get("stress", []), detector, method)
    stress = ranking_metrics(stress_table, model)
    stress["fault_scenarios_without_detected_incident"] = stress_missed

    summary = json.loads((PROCESSED_DIR / "dataset_summary.json").read_text())
    results = {
        "generated_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "dataset": summary,
        "config": {"detection_method_for_incidents": method, "statistical_window": s.statistical_window,
                   "statistical_threshold": s.statistical_threshold,
                   "isolation_forest_threshold": r(detector.threshold, 5), "step_seconds": s.step_seconds},
        "anomaly_detection": detection,
        "correlation": correlation,
        "root_cause": {"holdout": holdout, "cross_validation": cv, "leave_one_fault_type_out": lofo,
                       "stress_test": stress,
                       "feature_importance": model.feature_importance(),
                       "model": {k: model.metadata.get(k) for k in ("model_name", "trained_at", "training_rows",
                                                                     "training_incidents")}},
        "test_fault_scenarios": meta["test_fault_scenarios"],
        "normal_test_hours": meta["normal_test_hours"],
    }
    results["charts"] = charts(detection, correlation, holdout, cv, lofo, model.feature_importance(), meta["example"],
                               stress)
    results["runtime_seconds"] = r(time.time() - t0, 1)
    RESULTS_DIR.mkdir(parents=True, exist_ok=True)
    (RESULTS_DIR / "evaluation_results.json").write_text(json.dumps(results, indent=2, default=str))
    (RESULTS_DIR / "results.md").write_text(markdown(results))
    pd.DataFrame(holdout["rank_details"]).to_csv(RESULTS_DIR / "rca_test_rankings.csv", index=False)
    print((RESULTS_DIR / "results.md").read_text())


if __name__ == "__main__":
    main()
