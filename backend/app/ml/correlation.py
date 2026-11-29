"""Incident correlation: group related anomalies into incidents.

A single failure produces many anomalies (payment latency at 10:31, 10:31:30,
order errors at 10:32 ...). Engineers want ONE incident, not forty alerts.

Rule (applied to anomalies in time order). An anomaly joins an open group when it
happened within `max_gap_seconds` of the group's latest anomaly AND at least one
of these is true:
  1. same service      - the group already contains this service;
  2. dependency        - its service directly calls / is called by a group service;
  3. shared trace      - it shares an error trace ID with the group;
  4. similar errors    - its dominant error-log signature already appears in the group.
Otherwise it starts a new group. Groups with fewer than `min_anomalies`
anomalies are discarded as noise (e.g. a single benign CPU blip).

Every incident remembers WHICH rule linked each anomaly, so the grouping is
fully explainable.
"""
from __future__ import annotations

import re
from collections import Counter
from dataclasses import dataclass, field
from datetime import datetime, timedelta

import pandas as pd

SYMPTOMS = {
    "latency_ms": "Elevated latency",
    "error_rate": "Error rate spike",
    "cpu_usage": "CPU saturation",
    "memory_usage": "Memory pressure",
    "db_connections": "Database connection saturation",
    "request_count": "Traffic anomaly",
}


def log_signature(message: str) -> str:
    """Normalise a log message into a template: numbers, hex IDs and quoted values removed."""
    msg = re.sub(r"[0-9a-f]{16,}", "<id>", message.lower())
    msg = re.sub(r"'[^']*'", "<v>", msg)
    msg = re.sub(r"\d+(\.\d+)?", "<n>", msg)
    return msg[:120]


@dataclass
class ServiceSummary:
    service: str
    first_anomaly_at: datetime
    anomaly_count: int
    max_score: float
    top_metric: str


@dataclass
class IncidentCandidate:
    anomaly_ids: list[int]
    start_time: datetime
    end_time: datetime
    services: list[ServiceSummary]
    severity: str
    title: str
    summary: str
    link_reasons: Counter = field(default_factory=Counter)

    @property
    def service_names(self) -> list[str]:
        return [s.service for s in self.services]


def enrich_anomalies(
    anomalies: pd.DataFrame, logs: pd.DataFrame, spans: pd.DataFrame, step_seconds: int
) -> pd.DataFrame:
    """Attach `trace_ids` (error traces) and `signature` (dominant error log) to each anomaly."""
    a = anomalies.copy()
    a["trace_ids"] = [set() for _ in range(len(a))]
    a["signature"] = ""
    if a.empty:
        return a
    if spans is not None and not spans.empty:
        err = spans[spans["status_code"] == "ERROR"]
        if not err.empty:
            err_bucket = err["start_time"].dt.floor(f"{step_seconds}s")
            groups = err.groupby([err["service"], err_bucket])["trace_id"].apply(set).to_dict()
            a["trace_ids"] = [
                set(groups.get((s, pd.Timestamp(t).floor(f"{step_seconds}s")), set()))
                for s, t in zip(a["service"], a["timestamp"])
            ]
    if logs is not None and not logs.empty:
        bad = logs[logs["severity"].isin(["WARN", "ERROR", "CRITICAL"])]
        if not bad.empty:
            bucket = bad["timestamp"].dt.floor(f"{step_seconds}s")
            sig = (
                bad.assign(sig=bad["message"].map(log_signature), bucket=bucket)
                .groupby(["service", "bucket"])["sig"]
                .agg(lambda s: s.value_counts().index[0])
                .to_dict()
            )
            a["signature"] = [
                sig.get((s, pd.Timestamp(t).floor(f"{step_seconds}s")), "")
                for s, t in zip(a["service"], a["timestamp"])
            ]
    return a


def _severity(n_services: int, n_anomalies: int, max_error_rate: float) -> str:
    if max_error_rate >= 20 or n_services >= 4:
        return "critical"
    if max_error_rate >= 5 or n_services >= 3:
        return "high"
    if n_services >= 2 or n_anomalies >= 6:
        return "medium"
    return "low"


def correlate(
    anomalies: pd.DataFrame,
    dependencies: dict[str, list[str]],
    max_gap_seconds: int = 120,
    min_anomalies: int = 2,
) -> list[IncidentCandidate]:
    """Group anomalies into incidents.

    `anomalies` needs columns: anomaly_id, service, timestamp, score, top_metric,
    error_rate, trace_ids (set), signature (str).
    `dependencies` maps each service to the services it calls.
    """
    if anomalies.empty:
        return []

    def connected(a: str, b: str) -> bool:
        return b in dependencies.get(a, []) or a in dependencies.get(b, [])

    groups: list[dict] = []
    gap = timedelta(seconds=max_gap_seconds)
    for row in anomalies.sort_values(["timestamp", "service"], kind="stable").itertuples(index=False):
        ts = pd.Timestamp(row.timestamp).to_pydatetime()
        chosen, reason = None, ""
        for g in reversed(groups):  # most recent groups first
            if ts - g["last"] > gap:
                continue
            if row.service in g["services"]:
                chosen, reason = g, "same_service"
            elif any(connected(row.service, s) for s in g["services"]):
                chosen, reason = g, "dependency"
            elif row.trace_ids and row.trace_ids & g["traces"]:
                chosen, reason = g, "shared_trace"
            elif row.signature and row.signature in g["signatures"]:
                chosen, reason = g, "similar_errors"
            if chosen:
                break
        if chosen is None:
            chosen = {"rows": [], "services": set(), "traces": set(), "signatures": set(),
                      "last": ts, "reasons": Counter()}
            groups.append(chosen)
            reason = "new_group"
        chosen["rows"].append(row)
        chosen["services"].add(row.service)
        chosen["traces"] |= row.trace_ids or set()
        if row.signature:
            chosen["signatures"].add(row.signature)
        chosen["last"] = max(chosen["last"], ts)
        chosen["reasons"][reason] += 1

    incidents: list[IncidentCandidate] = []
    for g in groups:
        rows = g["rows"]
        if len(rows) < min_anomalies:
            continue
        df = pd.DataFrame([r._asdict() for r in rows])
        summaries = []
        for svc, grp in df.groupby("service"):
            summaries.append(
                ServiceSummary(
                    service=str(svc),
                    first_anomaly_at=pd.Timestamp(grp["timestamp"].min()).to_pydatetime(),
                    anomaly_count=int(len(grp)),
                    max_score=float(grp["score"].max()),
                    top_metric=str(grp["top_metric"].mode().iloc[0]),
                )
            )
        summaries.sort(key=lambda s: (s.first_anomaly_at, -s.max_score))
        severity = _severity(len(summaries), len(df), float(df["error_rate"].max()))
        first = summaries[0]
        symptom = SYMPTOMS.get(first.top_metric, "Anomalous behaviour")
        names = [s.service for s in summaries]
        title = f"{symptom} on {names[0]}" + (
            f" and {len(names) - 1} related service{'s' if len(names) > 2 else ''}" if len(names) > 1 else ""
        )
        summary = (
            f"{len(df)} anomalies across {len(names)} service(s) between "
            f"{df['timestamp'].min():%H:%M:%S} and {df['timestamp'].max():%H:%M:%S} UTC. "
            f"First anomalous service: {names[0]} ({SYMPTOMS.get(first.top_metric, first.top_metric).lower()}). "
            f"Services involved: {', '.join(names)}."
        )
        incidents.append(
            IncidentCandidate(
                anomaly_ids=[int(r.anomaly_id) for r in rows],
                start_time=pd.Timestamp(df["timestamp"].min()).to_pydatetime(),
                end_time=pd.Timestamp(df["timestamp"].max()).to_pydatetime(),
                services=summaries, severity=severity, title=title, summary=summary,
                link_reasons=g["reasons"],
            )
        )
    return incidents
