"""Telemetry simulator with controlled fault injection.

The simulator produces, for every service and every time step:
  * metrics  (CPU, memory, latency, error rate, request count, DB connections)
  * logs     (normal access logs, benign warnings, fault-specific errors)
  * traces   (one checkout trace and one browse trace per step, via OpenTelemetry)
  * deployments (some correlated with the fault, some unrelated distractors)
and a ground-truth record describing the injected fault.

How a fault works:
  1. The *root* service gets fault-specific metric changes (e.g. DB connections
     saturate at the pool limit and latency rises).
  2. Each *caller* of an affected service is hurt slightly later (0-1 samples for
     a direct caller, +1 per extra hop) and a little less (effect x0.7 per hop).
  3. Services *called by* an affected service see fewer requests, because some
     requests fail before reaching them (reduced throughput).

Realism / difficulty knobs (so the ML problem is not trivial):
  * Gaussian noise on every metric, a slow daily load cycle, and AR(1) drift.
  * Benign one-step spikes on random services (false-positive bait).
  * Occasional global load bursts that move all services together.
  * Random fault intensity (0.4-1.0); mild faults are genuinely hard to detect.
  * Deployments on unrelated services (a misleading "recent deployment" signal).
"""
from __future__ import annotations

import math
import random
from dataclasses import dataclass, field
from datetime import datetime, timedelta
from typing import Any

import numpy as np
import pandas as pd

from app.telemetry.topology import SERVICE_NAMES, SERVICES, callees_of, propagation_hops
from app.telemetry.tracing import SimulatedTracer, SpanPlan

METRICS = ["cpu_usage", "memory_usage", "latency_ms", "error_rate", "request_count", "db_connections"]


@dataclass(frozen=True)
class FaultDefinition:
    key: str
    label: str
    description: str
    primary_metrics: tuple[str, ...]
    blocks_downstream_calls: bool


FAULT_TYPES: dict[str, FaultDefinition] = {
    f.key: f
    for f in [
        FaultDefinition("cpu_spike", "CPU spike",
                        "A runaway computation saturates the container CPU limit.",
                        ("cpu_usage", "latency_ms"), False),
        FaultDefinition("memory_spike", "Memory spike",
                        "Heap usage grows steadily (memory leak) until garbage collection and OOM errors appear.",
                        ("memory_usage", "latency_ms"), False),
        FaultDefinition("db_connection_exhaustion", "Database connection exhaustion",
                        "All connections in the database pool are in use; requests wait for a free connection.",
                        ("db_connections", "latency_ms", "error_rate"), True),
        FaultDefinition("high_latency", "High request latency",
                        "Requests become slow (e.g. an inefficient query after a code change).",
                        ("latency_ms",), False),
        FaultDefinition("http_500_spike", "HTTP 500 error spike",
                        "A code defect makes a large fraction of requests fail with HTTP 500.",
                        ("error_rate",), True),
        FaultDefinition("service_crash", "Service crash",
                        "The process exits and restarts repeatedly; it serves almost no traffic.",
                        ("request_count", "cpu_usage", "error_rate"), True),
        FaultDefinition("dependency_timeout", "Dependency timeout",
                        "The service hangs on responses until callers hit their 3 s timeout.",
                        ("latency_ms", "error_rate"), True),
    ]
}


@dataclass
class FaultSpec:
    fault_type: str
    service: str
    start_step: int
    duration_steps: int
    intensity: float = 1.0
    ramp_steps: int = 2  # how many samples the fault takes to reach full strength

    def __post_init__(self) -> None:
        if self.fault_type not in FAULT_TYPES:
            raise ValueError(f"Unknown fault type '{self.fault_type}'")
        if self.service not in SERVICES:
            raise ValueError(f"Unknown service '{self.service}'")
        if not 0.1 <= self.intensity <= 1.0:
            raise ValueError("intensity must be between 0.1 and 1.0")
        if self.duration_steps < 1:
            raise ValueError("duration_steps must be >= 1")
        if not 1 <= self.ramp_steps <= 10:
            raise ValueError("ramp_steps must be between 1 and 10")


@dataclass
class SimulationResult:
    metrics: pd.DataFrame
    logs: pd.DataFrame
    spans: pd.DataFrame
    deployments: pd.DataFrame
    ground_truth: dict[str, Any] | None
    timestamps: list[datetime] = field(default_factory=list)


@dataclass
class _Effect:
    """Changes applied to one service at one step."""

    cpu_add: float = 0.0
    mem_add: float = 0.0
    lat_mult: float = 1.0
    lat_add: float = 0.0
    err_add: float = 0.0
    req_mult: float = 1.0
    db_add: float = 0.0
    cpu_mult: float = 1.0
    mem_mult: float = 1.0
    db_mult: float = 1.0
    role: str = "none"  # root | caller | callee | distractor | none
    fault_type: str = ""
    strength: float = 0.0  # 0..1, used for log generation
    blamed: str | None = None  # dependency a caller blames in its logs


# Faults that can be used as local distractors (they do not block downstream calls).
DISTRACTOR_FAULTS = {"cpu_spike", "memory_spike", "high_latency"}

# A callee is only labelled anomalous when its traffic drops by at least 15%
# (about 3x the normal request-count noise); smaller dips are not observable.
CALLEE_LABEL_THRESHOLD = 0.15


def _is_labelled(e: _Effect) -> bool:
    if e.role == "callee":
        return e.strength >= CALLEE_LABEL_THRESHOLD
    return e.role != "none" and e.strength > 0.05


def _phase(step: int, fault: FaultSpec, delay: int = 0) -> float:
    """Fault strength (0..1) at `step`: ramp up, plateau, short recovery tail."""
    s = step - delay
    start, end = fault.start_step, fault.start_step + fault.duration_steps
    if fault.fault_type == "memory_spike" and start <= s < end:
        return (s - start + 1) / fault.duration_steps  # steady leak
    if start <= s < end:
        return min(1.0, (s - start + 1) / float(fault.ramp_steps))
    if end <= s < end + 2:
        return 0.5 if s == end else 0.2
    return 0.0


def _root_effect(fault: FaultSpec, p: float) -> _Effect:
    b = SERVICES[fault.service]
    k = fault.intensity
    e = _Effect(role="root", strength=p * k, fault_type=fault.fault_type)
    ft = fault.fault_type
    if ft == "cpu_spike":
        e.cpu_add = (96 - b.cpu) * k * p
        e.lat_mult = 1 + 1.4 * k * p
        e.err_add = 0.8 * k * p
    elif ft == "memory_spike":
        e.mem_add = (93 - b.memory) * k * p
        late = max(0.0, (p - 0.6) / 0.4)
        e.lat_mult = 1 + 1.8 * k * late
        e.err_add = 4 * k * max(0.0, (p - 0.8) / 0.2)
        e.cpu_add = 10 * k * p
    elif ft == "db_connection_exhaustion":
        e.db_add = (b.db_pool_max - b.db_connections) * min(1.0, p * (0.6 + 0.4 * k) * 1.25)
        e.lat_mult = 1 + 4 * k * p
        e.err_add = 6 * k * p
        e.cpu_add = 4 * k * p
    elif ft == "high_latency":
        e.lat_mult = 1 + 5 * k * p
        e.cpu_add = 6 * k * p
        e.err_add = 0.5 * k * p
    elif ft == "http_500_spike":
        e.err_add = (10 + 20 * k) * p
        e.lat_mult = 1 + 0.3 * p
    elif ft == "service_crash":
        e.req_mult = 1 - 0.97 * p
        e.cpu_mult = 1 - 0.9 * p
        e.mem_mult = 1 - 0.85 * p
        e.lat_mult = 1 - 0.7 * p
        e.db_mult = 1 - 0.9 * p
        e.err_add = 40 * p
    elif ft == "dependency_timeout":
        target = 3000.0 / b.latency_ms
        e.lat_mult = 1 + (target - 1) * min(1.0, k + 0.2) * p
        e.err_add = 4 * k * p
        e.db_add = 3 * k * p
    return e


def _caller_effect(fault: FaultSpec, caller: str, hop: int, p: float, blamed: str) -> _Effect:
    """How much a caller `hop` steps away suffers (attenuated by 0.7 per hop)."""
    root = SERVICES[fault.service]
    k = fault.intensity
    a = k * (0.7 ** (hop - 1)) * p
    full = _root_effect(fault, 1.0)
    root_lat_increase = max(0.0, root.latency_ms * (full.lat_mult - 1))
    e = _Effect(role="caller", strength=a, blamed=blamed)
    ft = fault.fault_type
    if ft == "service_crash":
        e.err_add = 35 * a
        e.lat_add = 15 * a  # fail fast: connection refused
    elif ft == "dependency_timeout":
        e.lat_add = min(3000.0, root_lat_increase * 0.9) * a
        e.err_add = 15 * a
    else:
        e.lat_add = root_lat_increase * 0.6 * a
        e.err_add = full.err_add * 0.5 * a
    e.cpu_add = 3 * a
    if ft in ("db_connection_exhaustion", "high_latency", "dependency_timeout", "cpu_spike"):
        e.db_add = SERVICES[caller].db_connections * 0.15 * a  # threads hold connections while waiting
    return e


LOG_TEMPLATES: dict[str, list[tuple[str, str]]] = {
    "cpu_spike": [
        ("WARN", "CPU throttling detected: container at {cpu:.0f}% of its CPU limit"),
        ("WARN", "Request queue depth {queue} exceeds threshold 50"),
        ("ERROR", "Worker pool saturated; rejecting request to {endpoint}"),
    ],
    "memory_spike": [
        ("WARN", "Heap usage at {mem:.0f}% after full garbage collection"),
        ("WARN", "GC pause of {gc} ms exceeded 500 ms budget"),
        ("ERROR", "OutOfMemoryError: unable to allocate 64 MiB buffer for {endpoint}"),
    ],
    "db_connection_exhaustion": [
        ("ERROR", "Timeout acquiring DB connection from pool (size={pool}, waiting={queue})"),
        ("WARN", "Connection pool utilisation at 100% ({db:.0f}/{pool})"),
        ("ERROR", "OperationalError: connection pool exhausted while handling {endpoint}"),
    ],
    "high_latency": [
        ("WARN", "Slow request: {endpoint} took {lat:.0f} ms"),
        ("WARN", "p95 latency {lat:.0f} ms is above the 500 ms SLO"),
        ("WARN", "Slow query detected ({lat:.0f} ms): SELECT ... FROM line_items WHERE ..."),
    ],
    "http_500_spike": [
        ("ERROR", "Unhandled exception in {endpoint}: KeyError: 'customer_id'"),
        ("ERROR", "HTTP 500 Internal Server Error returned for {endpoint}"),
    ],
    "service_crash": [
        ("CRITICAL", "Process exited with code 137 (OOMKilled); container restarting"),
        ("ERROR", "Health check failed: connection refused on :8080"),
        ("ERROR", "Back-off restarting failed container (CrashLoopBackOff)"),
    ],
    "dependency_timeout": [
        ("WARN", "Request handler blocked for {lat:.0f} ms waiting on downstream gateway"),
        ("ERROR", "Thread pool exhausted: all 200 workers busy"),
    ],
}

CALLER_TEMPLATES: dict[str, list[tuple[str, str]]] = {
    "service_crash": [
        ("ERROR", "Connection refused: {dep}:8080"),
        ("WARN", "Circuit breaker OPEN for {dep} after 5 consecutive failures"),
    ],
    "dependency_timeout": [
        ("ERROR", "Timeout after 3000 ms calling {dep}"),
        ("WARN", "Retrying call to {dep} (attempt 2/3)"),
    ],
    "default": [
        ("WARN", "Slow response from {dep}: {lat:.0f} ms"),
        ("ERROR", "Upstream {dep} returned HTTP 503 Service Unavailable"),
    ],
}

BENIGN_WARNINGS = [
    ("WARN", "Slow query detected (412 ms) on a reporting endpoint"),
    ("WARN", "Retrying idempotent request after transient network error"),
    ("ERROR", "Request validation failed: missing field 'sku'"),
    ("WARN", "Cache miss ratio above 20% for key prefix 'product:'"),
]


def simulate(
    start_time: datetime,
    steps: int,
    fault: FaultSpec | None = None,
    seed: int = 0,
    step_seconds: int = 30,
    with_deployments: bool = True,
    with_noise_events: bool = True,
    distractor: FaultSpec | None = None,
) -> SimulationResult:
    """Generate `steps` samples per service starting at `start_time` (UTC).

    `distractor` is an optional, unrelated, *local* degradation on another service
    (e.g. a batch job hogging CPU) that overlaps the real fault. It does not
    propagate and is NOT the root cause; it exists to test robustness.
    """
    if distractor and distractor.fault_type not in DISTRACTOR_FAULTS:
        raise ValueError(f"distractor fault must be one of {sorted(DISTRACTOR_FAULTS)}")
    if steps < 1:
        raise ValueError("steps must be >= 1")
    if fault and fault.start_step >= steps:
        raise ValueError("fault starts after the simulated window ends")

    rng = np.random.default_rng(seed)
    prng = random.Random(seed)
    tracer = SimulatedTracer(seed)
    timestamps = [start_time + timedelta(seconds=step_seconds * i) for i in range(steps)]

    # --- shared load pattern -------------------------------------------------
    phase0 = rng.uniform(0, 2 * math.pi)
    load = np.empty(steps)
    drift = 0.0
    burst_left, burst_mult = 0, 1.0
    for t in range(steps):
        drift = 0.85 * drift + rng.normal(0, 0.015)
        if with_noise_events and burst_left == 0 and rng.random() < 0.004:
            burst_left, burst_mult = int(rng.integers(3, 6)), rng.uniform(1.2, 1.35)
        mult = burst_mult if burst_left > 0 else 1.0
        burst_left = max(0, burst_left - 1)
        load[t] = (1 + 0.12 * math.sin(phase0 + 2 * math.pi * t / 240) + drift) * mult

    # --- propagation plan ----------------------------------------------------
    hops: dict[str, int] = propagation_hops(fault.service) if fault else {}
    # Propagation delay in samples: a direct caller is hit in the SAME 30 s sample or
    # the next one (50/50); each further hop adds one sample. Same-sample propagation
    # is common in practice and makes "who failed first" genuinely ambiguous.
    delays = {svc: hop - 1 + int(rng.integers(0, 2)) for svc, hop in hops.items()}
    # Which dependency each caller blames in its logs: the nearest affected callee.
    blamed: dict[str, str] = {}
    if fault:
        for svc in hops:
            affected_deps = [d for d in SERVICES[svc].dependencies if d == fault.service or d in hops]
            blamed[svc] = fault.service if fault.service in affected_deps else affected_deps[0]

    callee_targets: dict[str, list[str]] = {}
    if fault and FAULT_TYPES[fault.fault_type].blocks_downstream_calls:
        for affected in [fault.service, *hops]:
            for callee in callees_of(affected):
                if callee != fault.service and callee not in hops:
                    callee_targets.setdefault(callee, []).append(affected)

    metric_rows: list[dict[str, Any]] = []
    log_rows: list[dict[str, Any]] = []
    effects_by_step: list[dict[str, _Effect]] = []
    mem_drift = {s: 0.0 for s in SERVICE_NAMES}
    callee_peak: dict[str, float] = {}

    for t, ts in enumerate(timestamps):
        effects: dict[str, _Effect] = {s: _Effect() for s in SERVICE_NAMES}
        if fault:
            effects[fault.service] = _root_effect(fault, _phase(t, fault))
            for svc, hop in hops.items():
                p = _phase(t, fault, delays[svc])
                effects[svc] = _caller_effect(fault, svc, hop, p, blamed[svc])
            for callee, sources in callee_targets.items():
                # Requests that fail upstream never reach the callee, so its traffic drops
                # in proportion to the upstream failure rate.
                drop = min(0.6, sum(effects[src].err_add / 100.0 for src in sources))
                if drop > 0.005:
                    effects[callee] = _Effect(req_mult=1 - drop, role="callee", strength=drop)
                    callee_peak[callee] = max(callee_peak.get(callee, 0.0), drop)
        if distractor and effects[distractor.service].role == "none":
            d = _root_effect(distractor, _phase(t, distractor))
            if d.strength > 0:
                d.role = "distractor"
                effects[distractor.service] = d
        effects_by_step.append(effects)

        for svc in SERVICE_NAMES:
            b = SERVICES[svc]
            e = effects[svc]
            mem_drift[svc] = 0.9 * mem_drift[svc] + rng.normal(0, 0.4)
            L = load[t]
            req = b.requests * L * (1 + rng.normal(0, 0.05)) * e.req_mult
            cpu = (b.cpu * (0.7 + 0.3 * L) + rng.normal(0, 2.0) + e.cpu_add) * e.cpu_mult
            mem = (b.memory + mem_drift[svc] + rng.normal(0, 1.2) + e.mem_add) * e.mem_mult
            lat = b.latency_ms * (1 + 0.25 * (L - 1)) * rng.lognormal(0, 0.08) * e.lat_mult + e.lat_add
            err = max(0.0, b.error_rate + rng.normal(0, b.error_rate * 0.35)) + e.err_add
            db = (b.db_connections * (0.8 + 0.2 * L) + rng.normal(0, 1.2) + e.db_add) * e.db_mult

            # Benign single-step spikes: they look anomalous but belong to no incident.
            if with_noise_events and rng.random() < 0.01:
                which = prng.choice(["cpu", "lat", "err"])
                if which == "cpu":
                    cpu += rng.uniform(20, 35)
                elif which == "lat":
                    lat *= rng.uniform(1.8, 2.6)
                else:
                    err += rng.uniform(2, 5)

            values = {
                "cpu_usage": float(np.clip(cpu, 0.5, 100)),
                "memory_usage": float(np.clip(mem, 1, 100)),
                "latency_ms": float(max(1.0, lat)),
                "error_rate": float(np.clip(err, 0, 100)),
                "request_count": float(max(0.0, req)),
                "db_connections": float(np.clip(db, 0, b.db_pool_max)),
            }
            metric_rows.append(
                {
                    "timestamp": ts,
                    "service": svc,
                    **{k: round(v, 3) for k, v in values.items()},
                    "gt_anomaly": _is_labelled(e),
                    "gt_role": e.role if _is_labelled(e) else "none",
                }
            )

    metrics = pd.DataFrame(metric_rows)

    # --- traces ----------------------------------------------------------------
    trace_ids: dict[tuple[int, str], tuple[str, str]] = {}  # (step, service) -> (trace, span)
    # Fast (timestamp, service) -> metric row lookup.
    by_step = {(r["timestamp"], r["service"]): r for r in metric_rows}
    for t, ts in enumerate(timestamps):
        def plan(svc: str, start: datetime, children: list[SpanPlan]) -> SpanPlan:
            row = by_step[(ts, svc)]
            err = prng.random() < min(0.98, row["error_rate"] / 100.0)
            dur = float(row["latency_ms"]) * prng.uniform(0.85, 1.15)
            child_end = max((c.duration_ms + (c.start - start).total_seconds() * 1000 for c in children), default=0)
            return SpanPlan(svc, SERVICES[svc].endpoints[0], start, max(dur, child_end + 1),
                            err or any(c.error for c in children), children)

        offset = timedelta(milliseconds=prng.randint(0, 20000))
        s0 = ts + offset
        ms = timedelta(milliseconds=2)
        checkout = plan("order-service", s0, [
            plan("auth-service", s0 + ms, []),
            plan("catalog-service", s0 + 2 * ms, [plan("inventory-service", s0 + 3 * ms, [])]),
            plan("inventory-service", s0 + 4 * ms, []),
            plan("payment-service", s0 + 5 * ms, [plan("auth-service", s0 + 6 * ms, [])]),
            plan("notification-service", s0 + 7 * ms, []),
        ])
        tracer.emit(checkout)
        browse_start = ts + timedelta(milliseconds=prng.randint(0, 20000))
        tracer.emit(plan("catalog-service", browse_start, [plan("inventory-service", browse_start + ms, [])]))

    spans = pd.DataFrame(tracer.drain())
    tracer.shutdown()
    if not spans.empty:
        # Map each (step, service) to one span so log lines can carry trace context.
        spans["step"] = ((spans["start_time"] - start_time).dt.total_seconds() // step_seconds).astype(int)
        for row in spans.itertuples():
            key = (row.step, row.service)
            if key not in trace_ids:
                trace_ids[key] = (row.trace_id, row.span_id)
        spans = spans.drop(columns=["step"])

    # --- logs --------------------------------------------------------------------
    for t, ts in enumerate(timestamps):
        effects = effects_by_step[t]
        for svc in SERVICE_NAMES:
            b = SERVICES[svc]
            e = effects[svc]
            row = by_step[(ts, svc)]
            trace_id, span_id = trace_ids.get((t, svc), (None, None))
            endpoint = prng.choice(b.endpoints)
            fields = {
                "cpu": row["cpu_usage"], "mem": row["memory_usage"], "lat": row["latency_ms"],
                "db": row["db_connections"], "pool": int(b.db_pool_max), "endpoint": endpoint,
                "queue": prng.randint(60, 240), "gc": prng.randint(600, 2400), "dep": e.blamed or "",
            }
            log_ts = ts + timedelta(milliseconds=prng.randint(0, step_seconds * 1000 - 1))
            status = 500 if prng.random() < row["error_rate"] / 100 else 200
            log_rows.append({
                "timestamp": log_ts, "service": svc, "severity": "INFO",
                "message": f"{endpoint} {status} {row['latency_ms']:.0f}ms",
                "trace_id": trace_id, "span_id": span_id,
            })
            if with_noise_events and prng.random() < 0.02:
                sev, msg = prng.choice(BENIGN_WARNINGS)
                log_rows.append({"timestamp": log_ts, "service": svc, "severity": sev, "message": msg,
                                 "trace_id": None, "span_id": None})
            if e.role in ("root", "distractor") and e.strength > 0.25 and prng.random() < 0.45 + 0.5 * e.strength:
                templates = LOG_TEMPLATES[e.fault_type]
                sev, msg = templates[0] if e.fault_type == "service_crash" and fault and t == fault.start_step \
                    else prng.choice(templates)
                log_rows.append({"timestamp": log_ts, "service": svc, "severity": sev,
                                 "message": msg.format(**fields), "trace_id": trace_id, "span_id": span_id})
            elif fault and e.role == "caller" and e.strength > 0.25 and prng.random() < 0.3 + 0.5 * e.strength:
                templates = CALLER_TEMPLATES.get(fault.fault_type, CALLER_TEMPLATES["default"])
                dep_lat = by_step[(ts, e.blamed)]["latency_ms"] if e.blamed else row["latency_ms"]
                sev, msg = prng.choice(templates)
                log_rows.append({"timestamp": log_ts, "service": svc, "severity": sev,
                                 "message": msg.format(**{**fields, "lat": dep_lat}),
                                 "trace_id": trace_id, "span_id": span_id})
    logs = pd.DataFrame(log_rows).sort_values("timestamp", kind="stable").reset_index(drop=True)

    # --- deployments -------------------------------------------------------------
    deploy_rows: list[dict[str, Any]] = []
    if with_deployments:
        if fault and prng.random() < 0.45 and fault.start_step > 1:
            when = max(0, fault.start_step - prng.randint(1, min(12, fault.start_step)))
            deploy_rows.append({"timestamp": timestamps[when], "service": fault.service,
                                "version": f"v{prng.randint(1, 4)}.{prng.randint(0, 30)}.{prng.randint(0, 9)}",
                                "description": "Routine release"})
        for svc in SERVICE_NAMES:
            if fault and svc == fault.service:
                continue
            if prng.random() < 0.12:
                when = prng.randint(0, steps - 1)
                deploy_rows.append({"timestamp": timestamps[when], "service": svc,
                                    "version": f"v{prng.randint(1, 4)}.{prng.randint(0, 30)}.{prng.randint(0, 9)}",
                                    "description": "Routine release"})
    deployments = pd.DataFrame(deploy_rows, columns=["timestamp", "service", "version", "description"])

    ground_truth = None
    if fault:
        end_step = min(steps - 1, fault.start_step + fault.duration_steps)
        affected = {
            svc: {"role": "caller", "hops": hop, "delay_steps": delays[svc], "blames": blamed[svc]}
            for svc, hop in hops.items()
        }
        for callee, sources in callee_targets.items():
            if callee_peak.get(callee, 0.0) < CALLEE_LABEL_THRESHOLD:
                continue  # traffic dip too small to be observable: not labelled as affected
            affected[callee] = {"role": "callee", "hops": None, "delay_steps": None,
                                "reduced_traffic_from": sorted(set(sources)),
                                "peak_traffic_drop": round(callee_peak[callee], 3)}
        ground_truth = {
            "fault_type": fault.fault_type,
            "root_service": fault.service,
            "intensity": round(fault.intensity, 3),
            "fault_start": timestamps[fault.start_step].isoformat(),
            "fault_end": timestamps[end_step].isoformat(),
            "start_step": fault.start_step,
            "duration_steps": fault.duration_steps,
            "ramp_steps": fault.ramp_steps,
            "affected_services": affected,
            "distractor": None if not distractor else {
                "service": distractor.service, "fault_type": distractor.fault_type,
                "intensity": round(distractor.intensity, 3),
                "start": timestamps[min(steps - 1, distractor.start_step)].isoformat(),
                "end": timestamps[min(steps - 1, distractor.start_step + distractor.duration_steps)].isoformat(),
            },
            "expected_propagation": [
                f"{fault.service} -> {svc} (hop {info['hops']})"
                for svc, info in sorted(affected.items(), key=lambda kv: kv[1]["hops"] or 99)
                if info["role"] == "caller"
            ],
        }

    return SimulationResult(metrics, logs, spans, deployments, ground_truth, timestamps)
