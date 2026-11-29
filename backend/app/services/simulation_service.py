"""Fault simulation job: generate telemetry -> store -> detect -> correlate -> rank root causes."""
from __future__ import annotations

import random
from datetime import datetime, timedelta
from typing import Any

from sqlalchemy import select

from app.core.config import get_settings
from app.core.timeutils import floor_to_step, utcnow
from app.database.session import session_scope
from app.models import Incident, SimulationRun
from app.services import anomaly_service, incident_service, root_cause_service
from app.services.jobs import JobContext, register
from app.services.telemetry_service import ensure_services, latest_timestamp, store_frames
from app.telemetry.simulator import FAULT_TYPES, FaultSpec, simulate


def plan_window(latest, now, baseline_steps: int, fault_and_recovery_steps: int, step_seconds: int):
    """Choose (start, baseline_steps) for a new simulation window.

    * No data yet: the window ends at 'now' and keeps the requested baseline.
    * Data exists: the window starts right after the latest sample (telemetry stays
      continuous, so the previous data serves as baseline) and the baseline is
      shortened so the window ends at 'now'.
    * Only if the fault itself does not fit before 'now' (simulations triggered
      back-to-back) does the window extend past the wall clock.
    """
    step = timedelta(seconds=step_seconds)
    end = floor_to_step(now, step_seconds)
    if latest is None:
        return end - (baseline_steps + fault_and_recovery_steps - 1) * step, baseline_steps
    start = latest + step
    gap_baseline = int((end - start) / step) + 1 - fault_and_recovery_steps
    if gap_baseline > MAX_FILL_STEPS:
        # Idle for hours: leave a gap in the data rather than generating hours of filler.
        return end - (baseline_steps + fault_and_recovery_steps - 1) * step, baseline_steps
    if gap_baseline >= 2:
        return start, gap_baseline  # fill exactly up to 'now'
    return start, 2  # back-to-back runs: the window extends slightly past the wall clock


MAX_FILL_STEPS = 240  # 2 hours of 30-second samples


@register("simulation")
def run_simulation(ctx: JobContext, params: dict[str, Any]) -> dict[str, Any]:
    s = get_settings()
    step_s = s.step_seconds
    fault_type = params["fault_type"]
    service = params.get("service")
    duration_steps = max(1, int(params.get("duration_minutes", 5) * 60 // step_s))
    baseline_steps = max(12, int(params.get("baseline_minutes", 10) * 60 // step_s))
    recovery_steps = int(params.get("recovery_minutes", 3) * 60 // step_s)
    seed = params.get("seed") if params.get("seed") is not None else random.randint(1, 10_000_000)

    with ctx.step("Plan simulation window"):
        with session_scope() as session:
            ensure_services(session)
            latest = latest_timestamp(session)
            if params.get("start_at"):  # used by the seed script to build history in the past
                start = floor_to_step(datetime.fromisoformat(str(params["start_at"])), step_s)
            elif params.get("continue_from_latest") and latest is not None:
                start = latest + timedelta(seconds=step_s)
            else:
                start, baseline_steps = plan_window(latest, utcnow(), baseline_steps,
                                                    duration_steps + recovery_steps, step_s)
            total = baseline_steps + duration_steps + recovery_steps
            run = SimulationRun(
                fault_type=fault_type, target_service=service if fault_type != "none" else None,
                intensity=float(params.get("intensity", 1.0)), window_start=start,
                window_end=start + (total - 1) * timedelta(seconds=step_s), status="running",
                job_id=ctx.job["id"],
            )
            session.add(run)
            session.flush()
            run_id = run.id
        ctx.log(f"Simulation run #{run_id}: {total} samples x 6 services from {start:%Y-%m-%d %H:%M:%S} UTC "
                f"(seed {seed})")

    with ctx.step("Generate telemetry"):
        fault = None
        if fault_type != "none":
            fault = FaultSpec(fault_type, service, start_step=baseline_steps, duration_steps=duration_steps,
                              intensity=float(params.get("intensity", 1.0)),
                              ramp_steps=int(params.get("ramp_steps", 2)))
            ctx.log(f"Injecting {FAULT_TYPES[fault_type].label.lower()} into {service} "
                    f"for {duration_steps} samples at intensity {fault.intensity:.2f}")
        else:
            ctx.log("No fault injected: generating normal telemetry only")
        result = simulate(start, total, fault, seed=seed, step_seconds=step_s)
        ctx.log(f"Generated {len(result.metrics)} metric samples, {len(result.logs)} log lines, "
                f"{len(result.spans)} spans, {len(result.deployments)} deployment events")

    with ctx.step("Ingest telemetry"):
        with session_scope() as session:
            counts = store_frames(session, result.metrics.drop(columns=["gt_anomaly", "gt_role"]), result.logs,
                                  result.spans, result.deployments, simulation_run_id=run_id)
            run = session.get(SimulationRun, run_id)
            if result.ground_truth:
                run.fault_start = start + baseline_steps * timedelta(seconds=step_s)
                run.fault_end = run.fault_start + duration_steps * timedelta(seconds=step_s)
                run.ground_truth = result.ground_truth
        ctx.log(f"Stored {counts}")

    window_start, window_end = start, start + (total - 1) * timedelta(seconds=step_s)
    with ctx.step("Detect anomalies"):
        with session_scope() as session:
            found = anomaly_service.detect_window(session, window_start, window_end)
        ctx.log(f"Scored {found['samples_scored']} samples: {found['isolation_forest']} Isolation Forest "
                f"anomalies, {found['statistical']} statistical anomalies")

    with ctx.step("Correlate anomalies into incidents"):
        with session_scope() as session:
            incidents = incident_service.correlate_window(session, window_start, window_end)
            incident_ids = [i.id for i in incidents]
        ctx.log(f"Created {len(incident_ids)} incident(s) using {s.detection_method} anomalies"
                + (f": {', '.join(f'INC-{i:04d}' for i in incident_ids)}" if incident_ids else ""))

    rca_summary = []
    with ctx.step("Rank root causes"):
        for iid in incident_ids:
            with session_scope() as session:
                inc = root_cause_service.analyze(session, iid)
                top = inc.predictions[0] if inc.predictions else None
                if top:
                    rca_summary.append({"incident_id": iid, "top_service": top.service.name,
                                        "score": top.score, "model": top.model_name})
                    ctx.log(f"INC-{iid:04d}: {top.service.name} ranked first (score {top.score:.3f}, "
                            f"{top.model_name})")

    with ctx.step("Compare with ground truth"):
        matched = None
        with session_scope() as session:
            run = session.get(SimulationRun, run_id)
            if run.fault_start and incident_ids:
                best, overlap = None, None
                for inc in session.scalars(select(Incident).where(Incident.id.in_(incident_ids))):
                    ov = (min(inc.end_time, run.fault_end + 3 * timedelta(seconds=step_s))
                          - max(inc.start_time, run.fault_start)).total_seconds()
                    if ov >= 0 and (overlap is None or ov > overlap):
                        best, overlap = inc, ov
                if best:
                    best.simulation_run_id = run.id
                    run.incident_id = best.id
                    matched = best.id
            top = next((r for r in rca_summary if r["incident_id"] == matched), None)
            outcome = {
                "injected_service": service if fault_type != "none" else None,
                "matched_incident_id": matched,
                "predicted_top_service": top["top_service"] if top else None,
                "top1_correct": (top["top_service"] == service) if top and fault_type != "none" else None,
            }
            run.status = "completed"
            run.summary = {"counts": counts, "anomalies": found, "incident_ids": incident_ids, **outcome}
        if fault_type == "none":
            ctx.log("Normal run: any incident created here is a false alarm by definition")
        elif matched is None:
            ctx.log("The injected fault was NOT turned into an incident (missed detection)", level="warning")
        else:
            verdict = "correct" if outcome["top1_correct"] else "incorrect"
            ctx.log(f"Ground truth root cause: {service}. Model top-1: {outcome['predicted_top_service']} ({verdict})")
    return {"simulation_run_id": run_id, "incident_ids": incident_ids, "rca": rca_summary, **outcome}
