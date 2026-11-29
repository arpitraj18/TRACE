"""Shared fixtures.

By default tests use an in-memory SQLite database, mock LLM/embeddings and inline
jobs, so `pytest` needs no Docker, no API keys and no money.
Set TEST_DATABASE_URL to run the same tests against PostgreSQL + pgvector, e.g.
    TEST_DATABASE_URL=postgresql+psycopg://trace:trace@localhost:5432/trace_test pytest
"""
from __future__ import annotations

import os
import time

# Configure the app BEFORE importing it.
os.environ["DATABASE_URL"] = os.environ.get("TEST_DATABASE_URL", "sqlite://")
os.environ.update({"LLM_PROVIDER": "mock", "LLM_API_KEY": "", "EMBEDDING_PROVIDER": "mock",
                   "EMBEDDING_API_KEY": "", "JOB_BACKEND": "inline", "ENVIRONMENT": "test", "LOG_LEVEL": "WARNING"})

import pytest  # noqa: E402
from fastapi.testclient import TestClient  # noqa: E402

from app.core.config import get_settings  # noqa: E402

get_settings.cache_clear()

from app.database.init_db import init_db  # noqa: E402
from app.database.session import Base, build_engine, get_session_factory, set_engine  # noqa: E402
from app.genai.rag.knowledge import ingest_directory  # noqa: E402
from app.services import jobs  # noqa: E402
from app.services.telemetry_service import ensure_services  # noqa: E402


@pytest.fixture(scope="session")
def engine():
    eng = build_engine(os.environ["DATABASE_URL"])
    set_engine(eng)
    Base.metadata.drop_all(eng)
    init_db(eng)
    with get_session_factory()() as s:
        ensure_services(s)
        ingest_directory(s)
        s.commit()
    yield eng
    Base.metadata.drop_all(eng)


@pytest.fixture()
def session(engine):
    s = get_session_factory()()
    yield s
    s.rollback()
    s.close()


@pytest.fixture(scope="session")
def client(engine):
    from app.main import app

    jobs.set_store(jobs.MemoryStore())
    with TestClient(app) as c:
        yield c


def wait_for_job(client: TestClient, job_id: str, timeout: float = 90) -> dict:
    deadline = time.time() + timeout
    while time.time() < deadline:
        job = client.get(f"/api/jobs/{job_id}").json()
        if job["status"] in ("succeeded", "failed"):
            return job
        time.sleep(0.2)
    raise AssertionError(f"job {job_id} did not finish in {timeout}s")


@pytest.fixture(scope="session")
def simulated_incident(client) -> dict:
    """One full simulation (payment DB exhaustion) shared by the API tests."""
    r = client.post("/api/incidents/simulate", json={"fault_type": "db_connection_exhaustion",
                                                     "service": "payment-service", "duration_minutes": 5,
                                                     "intensity": 0.9, "seed": 1234})
    assert r.status_code == 202, r.text
    job = wait_for_job(client, r.json()["id"])
    assert job["status"] == "succeeded", job
    return job["result"]
