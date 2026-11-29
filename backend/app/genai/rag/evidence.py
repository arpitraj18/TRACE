"""Evidence: every fact the assistant is allowed to talk about, each with an ID.

    E#  observed telemetry facts (computed from stored metrics)
    L#  observed log lines (copied from stored logs, never generated)
    T#  observed distributed traces with failing spans
    G#  observed deployment events
    P#  ML predictions (anomaly detector, root-cause model)
    D#  retrieved runbook chunks
    H#  retrieved historical incidents / postmortems

The LLM receives this list and must cite IDs for its statements. The validator
then rejects citations of IDs that do not exist. Because evidence is built from
the database by deterministic code, the LLM never needs to (and is not allowed
to) invent logs, metrics or incidents.
"""
from __future__ import annotations

import json
from dataclasses import asdict, dataclass, field
from datetime import timedelta
from typing import Any

from sqlalchemy.orm import Session

from app.core.config import get_settings
from app.genai.retrieval.hybrid import RetrievedChunk, hybrid_search
from app.ml.anomaly_detection.statistical import floored_std
from app.ml.correlation import SYMPTOMS
from app.ml.root_cause.features import FEATURE_DESCRIPTIONS
from app.models import Incident
from app.services import incident_service
from app.services.telemetry_service import load_frames
from app.telemetry.simulator import METRICS

KIND_BY_PREFIX = {"E": "observed", "L": "observed", "T": "observed", "G": "observed",
                  "P": "ml_prediction", "D": "document", "H": "history"}
UNITS = {"cpu_usage": "%", "memory_usage": "%", "latency_ms": " ms", "error_rate": "%",
         "request_count": " req/sample", "db_connections": " connections"}


@dataclass
class EvidenceItem:
    id: str
    kind: str
    source: str
    text: str
    data: dict[str, Any] = field(default_factory=dict)


@dataclass
class EvidenceBundle:
    incident_id: int
    items: list[EvidenceItem]
    services: list[str]
    top_candidate: str | None
    model_name: str | None
    retrieval_query: str

    def ids(self) -> set[str]:
        return {i.id for i in self.items}

    def by_prefix(self, prefix: str) -> list[EvidenceItem]:
        return [i for i in self.items if i.id.startswith(prefix)]

    def to_prompt(self) -> str:
        return "\n".join(f"[{i.id}] ({i.kind}; {i.source}) {i.text}" for i in self.items)

    def as_dicts(self) -> list[dict[str, Any]]:
        # Round-trip through JSON so datetimes become ISO strings (safe for a JSON column).
        return json.loads(json.dumps([asdict(i) for i in self.items], default=str))


def retrieval_query(inc: Incident, top_service: str | None, log_messages: list[str]) -> str:
    symptoms = sorted({SYMPTOMS.get(s.top_metric, s.top_metric) for s in inc.services})
    parts = [inc.title, "Symptoms: " + ", ".join(symptoms),
             "Services: " + ", ".join(s.service.name for s in inc.services)]
    if top_service:
        parts.append(f"Leading root cause candidate: {top_service}")
    parts += log_messages[:3]
    return ". ".join(parts)


def _metric_facts(session: Session, inc: Incident) -> list[EvidenceItem]:
    s = get_settings()
    step = timedelta(seconds=s.step_seconds)
    metrics, *_ = load_frames(session, inc.start_time - 22 * step, inc.end_time + step,
                              services=[x.service.name for x in inc.services],
                              include_logs=False, include_spans=False)
    facts: list[EvidenceItem] = []
    if metrics.empty:
        return facts
    for svc_row in sorted(inc.services, key=lambda x: x.first_anomaly_at):
        svc = svc_row.service.name
        d = metrics[metrics["service"] == svc]
        base = d[d["timestamp"] < inc.start_time - step]
        win = d[(d["timestamp"] >= inc.start_time - step) & (d["timestamp"] <= inc.end_time)]
        if base.empty or win.empty:
            continue
        candidates = []
        for m in METRICS:
            mean = float(base[m].mean())
            std = floored_std(m, mean, float(base[m].std(ddof=1) or 0.0))  # same floor as the ML features
            if m == "request_count":
                idx = win[m].idxmin()
                dev = (mean - float(win.loc[idx, m])) / std
            else:
                idx = win[m].idxmax()
                dev = (float(win.loc[idx, m]) - mean) / std
            candidates.append((dev, m, mean, float(win.loc[idx, m]), win.loc[idx, "timestamp"]))
        candidates.sort(reverse=True)
        for dev, m, mean, peak, ts in candidates[:2]:
            if dev < 3:
                continue
            verb = "dropped to" if m == "request_count" else "peaked at"
            facts.append(EvidenceItem(
                id="", kind="observed", source=f"telemetry:{svc}",
                text=f"{svc} {m} {verb} {peak:.1f}{UNITS[m]} at {ts:%H:%M:%S} UTC versus a pre-incident "
                     f"mean of {mean:.1f}{UNITS[m]} ({dev:.1f} standard deviations).",
                data={"service": svc, "metric": m, "peak": round(peak, 3), "baseline_mean": round(mean, 3),
                      "deviation_sd": round(dev, 2), "timestamp": ts.isoformat()},
            ))
    return facts


def build_evidence(session: Session, inc: Incident, extra_query: str | None = None,
                   retrieved: list[RetrievedChunk] | None = None) -> tuple[EvidenceBundle, list[RetrievedChunk]]:
    items: list[EvidenceItem] = []
    items += _metric_facts(session, inc)
    ev = incident_service.evidence(session, inc, log_limit=10)
    for log in ev["logs"][:10]:
        items.append(EvidenceItem(
            id="", kind="observed", source=f"logs:{log['service']}",
            text=f"{log['severity']} {log['service']} at {log['timestamp']:%H:%M:%S} UTC: \"{log['message']}\""
                 + (f" (similar lines: {log['count']})" if log["count"] > 1 else ""),
            data={"log_id": log["id"], "trace_id": log["trace_id"], "count": log["count"]},
        ))
    for t in ev["traces"][:4]:
        items.append(EvidenceItem(
            id="", kind="observed", source=f"trace:{t['trace_id']}",
            text=f"Trace {t['trace_id'][:16]} has {t['error_spans']} failing span(s); failing services: "
                 f"{', '.join(t['failing_services'])}; services in trace: {', '.join(t['services'])}.",
            data=t,
        ))
    for d in ev["deployments"]:
        items.append(EvidenceItem(
            id="", kind="observed", source=f"deployments:{d['service']}",
            text=f"Deployment {d['version']} of {d['service']} at {d['timestamp']:%H:%M:%S} UTC.", data=d,
        ))

    # ---- ML predictions -------------------------------------------------------------
    preds = sorted(inc.predictions, key=lambda p: p.rank)
    first = min(inc.services, key=lambda x: x.first_anomaly_at) if inc.services else None
    if first:
        items.append(EvidenceItem(
            id="", kind="ml_prediction", source=f"anomaly-detection:{inc.detection_method}",
            text=f"The {inc.detection_method} detector flagged {sum(s.anomaly_count for s in inc.services)} "
                 f"anomalous samples across {len(inc.services)} service(s); the first was on "
                 f"{first.service.name} at {first.first_anomaly_at:%H:%M:%S} UTC.",
        ))
    for p in preds[:3]:
        top_feats = sorted(p.contributions.items(), key=lambda kv: -kv[1])[:3]
        feat_txt = "; ".join(f"{f}={p.features.get(f, 0):.2f} (contribution {c:+.2f})" for f, c in top_feats)
        items.append(EvidenceItem(
            id="", kind="ml_prediction", source=f"root-cause:{p.model_name}",
            text=f"Rank {p.rank}: {p.service.name} with ranking score {p.score:.3f} (not a calibrated "
                 f"probability). {p.explanation}" + (f" Top feature contributions: {feat_txt}." if feat_txt else ""),
            data={"service": p.service.name, "rank": p.rank, "score": p.score, "features": p.features,
                  "contributions": p.contributions,
                  "feature_descriptions": {f: FEATURE_DESCRIPTIONS[f] for f, _ in top_feats}},
        ))

    # ---- retrieval --------------------------------------------------------------------
    top_service = preds[0].service.name if preds else None
    query = retrieval_query(inc, top_service, [i.data.get("message", i.text) for i in items if i.source.startswith("logs")])
    if extra_query:
        query = f"{extra_query}. {query}"
    if retrieved is None:
        k = get_settings().retrieval_top_k
        retrieved = hybrid_search(session, query, k=k, doc_types=["runbook"]) + \
            hybrid_search(session, query, k=3, doc_types=["postmortem", "incident"])
        # Never offer the incident's own record as "historical".
        retrieved = [r for r in retrieved if r.slug != f"incident-{inc.id}"]
    for r in retrieved:
        prefix = "D" if r.doc_type == "runbook" else "H"
        items.append(EvidenceItem(
            id=prefix, kind="document" if prefix == "D" else "history", source=r.chunk_ref,
            text=f"{r.title} / {r.heading or 'Introduction'}: {r.content}",
            data={"slug": r.slug, "title": r.title, "heading": r.heading, "doc_type": r.doc_type,
                  "chunk_id": r.chunk_id, "rrf_score": round(r.rrf_score, 5), "vector_rank": r.vector_rank,
                  "keyword_rank": r.keyword_rank},
        ))

    # ---- assign stable IDs ---------------------------------------------------------------
    counters: dict[str, int] = {}
    for it in items:
        prefix = it.id or {"observed": "E", "ml_prediction": "P"}[it.kind]
        if it.source.startswith("logs:"):
            prefix = "L"
        elif it.source.startswith("trace:"):
            prefix = "T"
        elif it.source.startswith("deployments:"):
            prefix = "G"
        counters[prefix] = counters.get(prefix, 0) + 1
        it.id = f"{prefix}{counters[prefix]}"
        it.kind = KIND_BY_PREFIX[prefix]
    bundle = EvidenceBundle(
        incident_id=inc.id, items=items, services=[s.service.name for s in inc.services],
        top_candidate=top_service, model_name=preds[0].model_name if preds else None, retrieval_query=query,
    )
    return bundle, retrieved
