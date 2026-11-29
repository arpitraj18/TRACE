"""Models, persistence and portable column types."""
from datetime import datetime, timedelta, timezone

import pandas as pd
from sqlalchemy import select

from app.core.config import get_settings
from app.models import DocumentChunk, Runbook, Service, TelemetryRecord
from app.services.telemetry_service import load_frames, store_frames


def test_services_are_seeded_with_dependencies(session):
    svc = session.scalar(select(Service).where(Service.name == "order-service"))
    assert "payment-service" in svc.dependencies
    assert session.query(Service).count() == 6


def test_timestamps_round_trip_as_utc(session):
    ts = datetime(2020, 5, 1, 12, 0, tzinfo=timezone(timedelta(hours=5, minutes=30)))  # IST input
    df = pd.DataFrame([{"timestamp": ts, "service": "auth-service", "cpu_usage": 10, "memory_usage": 20,
                        "latency_ms": 30, "error_rate": 0.1, "request_count": 100, "db_connections": 5}])
    store_frames(session, df, source="test")
    row = session.scalar(select(TelemetryRecord).where(TelemetryRecord.source == "test"))
    assert row.timestamp.tzinfo is not None
    assert row.timestamp == datetime(2020, 5, 1, 6, 30, tzinfo=timezone.utc)


def test_duplicate_samples_are_ignored(session):
    ts = datetime(2020, 6, 1, tzinfo=timezone.utc)
    df = pd.DataFrame([{"timestamp": ts, "service": "auth-service", "cpu_usage": 10, "memory_usage": 20,
                        "latency_ms": 30, "error_rate": 0.1, "request_count": 100, "db_connections": 5}])
    assert store_frames(session, df)["metrics"] == 1
    assert store_frames(session, df)["metrics"] == 0
    metrics, *_ = load_frames(session, ts - timedelta(minutes=1), ts + timedelta(minutes=1))
    assert len(metrics) == 1 and metrics.iloc[0]["service"] == "auth-service"


def test_embeddings_are_stored_with_configured_dimension(session):
    chunk = session.scalar(select(DocumentChunk).limit(1))
    assert chunk is not None
    assert len(chunk.embedding) == get_settings().embedding_dim
    assert chunk.runbook.slug and chunk.ref_id.startswith(chunk.runbook.slug)


def test_knowledge_base_contains_runbooks_and_postmortems(session):
    types = {r.doc_type for r in session.scalars(select(Runbook))}
    assert {"runbook", "postmortem"} <= types
