"""Distributed trace generation with the OpenTelemetry SDK.

We use the real OpenTelemetry SDK to create spans, so trace IDs, span IDs and
parent/child relationships follow the OpenTelemetry data model exactly. Because
the services are simulated, we give each span an explicit start and end time
instead of measuring wall-clock time, and export spans to memory rather than to
a collector.

A seeded `IdGenerator` makes trace and span IDs reproducible for a given seed.
"""
from __future__ import annotations

import random
from dataclasses import dataclass
from datetime import datetime, timezone

from opentelemetry import trace
from opentelemetry.sdk.resources import Resource
from opentelemetry.sdk.trace import TracerProvider
from opentelemetry.sdk.trace.export import SimpleSpanProcessor
from opentelemetry.sdk.trace.export.in_memory_span_exporter import InMemorySpanExporter
from opentelemetry.sdk.trace.id_generator import IdGenerator
from opentelemetry.trace import Status, StatusCode


class SeededIdGenerator(IdGenerator):
    def __init__(self, seed: int):
        self._rng = random.Random(seed)

    def generate_span_id(self) -> int:
        return self._rng.getrandbits(64) or 1

    def generate_trace_id(self) -> int:
        return self._rng.getrandbits(128) or 1


@dataclass
class SpanPlan:
    """What one simulated call looks like before we turn it into an OTel span."""

    service: str
    operation: str
    start: datetime
    duration_ms: float
    error: bool
    children: list[SpanPlan]


class SimulatedTracer:
    def __init__(self, seed: int):
        self.exporter = InMemorySpanExporter()
        self.provider = TracerProvider(
            resource=Resource.create({"service.namespace": "trace-sim"}),
            id_generator=SeededIdGenerator(seed),
        )
        self.provider.add_span_processor(SimpleSpanProcessor(self.exporter))
        # A private tracer; we never install a global provider.
        self.tracer = self.provider.get_tracer("trace.simulator")

    def emit(self, plan: SpanPlan) -> str:
        """Create spans for a call tree and return the trace ID (32 hex chars)."""
        return self._emit(plan, parent_context=None)

    def _emit(self, plan: SpanPlan, parent_context) -> str:
        start_ns = int(plan.start.timestamp() * 1e9)
        span = self.tracer.start_span(
            plan.operation,
            context=parent_context,
            start_time=start_ns,
            attributes={"service.name": plan.service, "simulated": True},
        )
        if plan.error:
            span.set_status(Status(StatusCode.ERROR, "simulated failure"))
        ctx = trace.set_span_in_context(span)
        for child in plan.children:
            self._emit(child, ctx)
        span.end(end_time=start_ns + int(plan.duration_ms * 1e6))
        return format(span.get_span_context().trace_id, "032x")

    def drain(self) -> list[dict]:
        """Return finished spans as plain dictionaries and clear the exporter."""
        rows = []
        for s in self.exporter.get_finished_spans():
            rows.append(
                {
                    "trace_id": format(s.context.trace_id, "032x"),
                    "span_id": format(s.context.span_id, "016x"),
                    "parent_span_id": format(s.parent.span_id, "016x") if s.parent else None,
                    "service": s.attributes.get("service.name"),
                    "operation": s.name,
                    "start_time": datetime.fromtimestamp(s.start_time / 1e9, tz=timezone.utc),
                    "duration_ms": round((s.end_time - s.start_time) / 1e6, 3),
                    "status_code": "ERROR" if s.status.status_code == StatusCode.ERROR else "OK",
                }
            )
        self.exporter.clear()
        return rows

    def shutdown(self) -> None:
        self.provider.shutdown()
