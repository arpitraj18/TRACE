"""Helpers shared by the offline ML scripts in this folder.

These scripts import the SAME detection, correlation and feature code that the
backend uses (backend/app/ml), so offline experiments and the live application
cannot drift apart.
"""
from __future__ import annotations

import json
import sys
from dataclasses import dataclass
from datetime import datetime, timedelta
from pathlib import Path

import pandas as pd

REPO_ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO_ROOT / "backend"))

from app.core.config import get_settings  # noqa: E402
from app.ml.anomaly_detection.isolation_forest import IsolationForestDetector  # noqa: E402
from app.ml.correlation import IncidentCandidate  # noqa: E402
from app.ml.pipeline import detect_incidents, score_metrics  # noqa: E402
from app.ml.root_cause.features import build_candidate_features  # noqa: E402
from app.telemetry.topology import SERVICES  # noqa: E402

RAW_DIR = REPO_ROOT / "data" / "raw"
PROCESSED_DIR = REPO_ROOT / "data" / "processed"
SAMPLE_DIR = REPO_ROOT / "data" / "sample"
RESULTS_DIR = REPO_ROOT / "evaluation" / "results"
CHARTS_DIR = REPO_ROOT / "evaluation" / "charts"
ARTIFACTS_DIR = REPO_ROOT / "backend" / "app" / "ml" / "artifacts"
DEPENDENCIES = {name: list(p.dependencies) for name, p in SERVICES.items()}


def settings():
    return get_settings()


@dataclass
class Dataset:
    telemetry: pd.DataFrame
    logs: pd.DataFrame
    spans: pd.DataFrame
    deployments: pd.DataFrame
    scenarios: list[dict]
    split: dict[str, list[str]]

    def scenario(self, sid: str) -> dict:
        return next(s for s in self.scenarios if s["scenario_id"] == sid)

    def frames(self, sid: str) -> tuple[pd.DataFrame, pd.DataFrame, pd.DataFrame, pd.DataFrame]:
        return (
            self._telemetry_groups.get_group(sid).reset_index(drop=True),
            self._get(self._log_groups, sid, self.logs),
            self._get(self._span_groups, sid, self.spans),
            self._get(self._deploy_groups, sid, self.deployments),
        )

    @staticmethod
    def _get(groups, sid, frame):
        try:
            return groups.get_group(sid).reset_index(drop=True)
        except KeyError:
            return frame.iloc[0:0]

    def __post_init__(self) -> None:
        self._telemetry_groups = self.telemetry.groupby("scenario_id")
        self._log_groups = self.logs.groupby("scenario_id")
        self._span_groups = self.spans.groupby("scenario_id")
        self._deploy_groups = self.deployments.groupby("scenario_id")


def load_dataset() -> Dataset:
    if not (RAW_DIR / "telemetry.csv.gz").exists():
        raise SystemExit("Dataset not found. Run `python ml/generate_dataset.py` first.")
    ts_cols = {"telemetry": ["timestamp"], "logs": ["timestamp"], "spans": ["start_time"],
               "deployments": ["timestamp"]}
    frames = {}
    for name, cols in ts_cols.items():
        df = pd.read_csv(RAW_DIR / f"{name}.csv.gz")
        for c in cols:
            df[c] = pd.to_datetime(df[c], utc=True, format="ISO8601")
        frames[name] = df
    scenarios = json.loads((PROCESSED_DIR / "scenarios.json").read_text())
    split = json.loads((PROCESSED_DIR / "split.json").read_text())
    return Dataset(frames["telemetry"], frames["logs"], frames["spans"], frames["deployments"],
                   scenarios, split)


def fault_window(scn: dict) -> tuple[datetime, datetime]:
    return (pd.Timestamp(scn["fault_start"]).to_pydatetime(), pd.Timestamp(scn["fault_end"]).to_pydatetime())


def match_incident(incidents: list[IncidentCandidate], scn: dict, step_seconds: int) -> IncidentCandidate | None:
    """The detected incident that best overlaps the injected fault window (None if missed)."""
    start, end = fault_window(scn)
    end = end + timedelta(seconds=3 * step_seconds)  # allow for propagation delay and recovery tail
    best, best_overlap = None, 0.0
    for inc in incidents:
        overlap = (min(inc.end_time, end) - max(inc.start_time, start)).total_seconds()
        if overlap >= 0 and (best is None or overlap > best_overlap):
            best, best_overlap = inc, overlap
    return best


def scenario_features(
    ds: Dataset, sid: str, detector: IsolationForestDetector, method: str
) -> tuple[pd.DataFrame | None, IncidentCandidate | None, list[IncidentCandidate]]:
    """Run detection + correlation on one scenario and build RCA features for the matched incident."""
    s = settings()
    metrics, logs, spans, deps = ds.frames(sid)
    scores = score_metrics(metrics, detector, s.statistical_window, s.statistical_threshold)
    incidents = detect_incidents(metrics, scores, logs, spans, DEPENDENCIES, method, s.step_seconds)
    scn = ds.scenario(sid)
    inc = match_incident(incidents, scn, s.step_seconds)
    if inc is None:
        return None, None, incidents
    flag_col = "if_flag" if method == "isolation_forest" else "stat_flag"
    feats = build_candidate_features(
        metrics, scores, inc.start_time, inc.end_time, DEPENDENCIES, s.step_seconds,
        logs=logs, deployments=deps, fallback_baselines=detector.baselines, flag_column=flag_col,
    )
    feats["label"] = (feats.index == scn["root_service"]).astype(int)
    feats["scenario_id"] = sid
    feats["fault_type"] = scn["fault_type"]
    return feats, inc, incidents
