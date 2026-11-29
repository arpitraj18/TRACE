"""Initialise the database, load the knowledge base and (optionally) create demo history.

Usage (from the repository root, with the backend's dependencies installed):
    python scripts/seed_database.py                    # tables + services + runbooks
    python scripts/seed_database.py --demo             # ... plus ~2 hours of simulated history and 3 incidents
    python scripts/seed_database.py --reset --yes      # DROP all TRACE tables first (destroys data)
    python scripts/seed_database.py --reset-knowledge  # rebuild runbooks/chunks (needed after changing EMBEDDING_DIM)

All demo data is SIMULATED telemetry and is labelled as such in the UI.
"""
from __future__ import annotations

import argparse
import sys
from datetime import timedelta
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "backend"))

from sqlalchemy import select  # noqa: E402

from app.core.config import get_settings  # noqa: E402
from app.core.logging import configure_logging  # noqa: E402
from app.core.timeutils import floor_to_step, utcnow  # noqa: E402
from app.database.init_db import init_db  # noqa: E402
from app.database.session import Base, get_engine, session_scope  # noqa: E402
from app.genai.rag.knowledge import ingest_directory  # noqa: E402
from app.models import DocumentChunk, Incident, Runbook, TelemetryRecord  # noqa: E402
from app.services import incident_service, jobs  # noqa: E402
from app.services.simulation_service import run_simulation  # noqa: E402
from app.services.telemetry_service import ensure_services  # noqa: E402

DEMO_PLAN = [
    {"fault_type": "none", "duration_minutes": 50, "baseline_minutes": 10, "recovery_minutes": 0, "seed": 11},
    {"fault_type": "db_connection_exhaustion", "service": "payment-service", "duration_minutes": 6,
     "intensity": 0.85, "baseline_minutes": 10, "recovery_minutes": 4, "seed": 21},
    {"fault_type": "none", "duration_minutes": 15, "baseline_minutes": 6, "recovery_minutes": 0, "seed": 31},
    {"fault_type": "cpu_spike", "service": "inventory-service", "duration_minutes": 5, "intensity": 0.9,
     "baseline_minutes": 8, "recovery_minutes": 4, "seed": 41},
    {"fault_type": "none", "duration_minutes": 12, "baseline_minutes": 6, "recovery_minutes": 0, "seed": 51},
    {"fault_type": "dependency_timeout", "service": "notification-service", "duration_minutes": 5,
     "intensity": 0.9, "baseline_minutes": 8, "recovery_minutes": 4, "seed": 61},
]


def run_job_sync(params: dict) -> dict:
    """Execute a simulation job in this process and print its log as it would appear in the UI."""
    store = jobs.MemoryStore()
    job = {"id": f"seed-{params.get('seed')}", "kind": "simulation", "status": "queued", "params": params,
           "steps": [], "logs": [], "result": None, "error": None, "created_at": "", "updated_at": "",
           "backend": "seed-script"}
    jobs.execute(job, store)
    for line in job["logs"]:
        if line["level"] != "debug":
            print(f"   {line['message']}")
    if job["status"] != "succeeded":
        raise SystemExit(f"Seed simulation failed: {job['error']}")
    return job["result"]


def create_demo_history() -> None:
    s = get_settings()
    total_minutes = sum(p["duration_minutes"] + p["baseline_minutes"] + p["recovery_minutes"] for p in DEMO_PLAN)
    # End the history 20 minutes ago so the first live simulation in a demo has room before "now".
    start = floor_to_step(utcnow() - timedelta(minutes=total_minutes + 20), s.step_seconds)
    results = []
    for i, plan in enumerate(DEMO_PLAN):
        params = {**plan, "start_at": start.isoformat()} if i == 0 else {**plan, "continue_from_latest": True}
        label = plan["fault_type"] if plan["fault_type"] == "none" else f"{plan['fault_type']} on {plan['service']}"
        print(f"-> Simulation {i + 1}/{len(DEMO_PLAN)}: {label}")
        results.append(run_job_sync(params))
    # Resolve the first fault's incident after generating its report, so it becomes a "historical incident".
    first = next((r for r in results if r.get("matched_incident_id")), None)
    if first:
        from app.genai.workflows.investigation import run_investigation

        with session_scope() as session:
            run_investigation(session, first["matched_incident_id"])
            incident_service.update_status(session, first["matched_incident_id"], "resolved")
        print(f"-> INC-{first['matched_incident_id']:04d}: investigation report generated and incident resolved "
              "(indexed as a historical incident)")


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--demo", action="store_true", help="generate simulated demo history")
    parser.add_argument("--reset", action="store_true", help="drop ALL TRACE tables before seeding")
    parser.add_argument("--yes", action="store_true", help="confirm --reset")
    parser.add_argument("--reset-knowledge", action="store_true", help="rebuild runbooks and document chunks")
    parser.add_argument("--force-reembed", action="store_true", help="re-embed every document")
    args = parser.parse_args()
    configure_logging("WARNING")
    engine = get_engine()
    print(f"Database: {engine.url.render_as_string(hide_password=True)}")
    if args.reset:
        if not args.yes:
            raise SystemExit("--reset deletes all TRACE data. Re-run with --reset --yes to confirm.")
        Base.metadata.drop_all(engine)
        print("Dropped all TRACE tables")
    if args.reset_knowledge:
        Base.metadata.drop_all(engine, tables=[DocumentChunk.__table__, Runbook.__table__])
        print("Dropped knowledge-base tables")
    init_db(engine)
    with session_scope() as session:
        ensure_services(session)
        stats = ingest_directory(session, force=args.force_reembed)
        print(f"Services ready; knowledge base: {stats['documents']} documents, {stats['chunks']} chunks "
              f"({stats['changed']} (re)embedded)")
    if args.demo:
        with session_scope() as session:
            has_data = session.scalar(select(TelemetryRecord.id).limit(1)) is not None
        if has_data:
            print("Telemetry already exists; skipping demo history (use --reset --yes to start fresh).")
        else:
            create_demo_history()
    with session_scope() as session:
        n = len(session.scalars(select(Incident)).all())
    print(f"Done. Incidents in database: {n}")


if __name__ == "__main__":
    main()
