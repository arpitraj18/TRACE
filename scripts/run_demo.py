"""End-to-end demo through the HTTP API (the same calls the frontend makes).

Usage:  python scripts/run_demo.py [--api http://localhost:8000] [--fault db_connection_exhaustion]
                                   [--service payment-service]

Steps: health check -> trigger fault -> follow the job log -> open the incident ->
root-cause ranking -> AI investigation report -> one follow-up question.
Only needs `httpx` (pip install httpx).
"""
from __future__ import annotations

import argparse
import sys
import time

import httpx


def main() -> None:
    p = argparse.ArgumentParser()
    p.add_argument("--api", default="http://localhost:8000")
    p.add_argument("--fault", default="db_connection_exhaustion")
    p.add_argument("--service", default="payment-service")
    p.add_argument("--intensity", type=float, default=0.85)
    p.add_argument("--duration", type=float, default=5)
    a = p.parse_args()
    c = httpx.Client(base_url=a.api, timeout=120)

    def call(method: str, path: str, **kw):
        r = c.request(method, path, **kw)
        if r.status_code >= 400:
            sys.exit(f"{method} {path} -> {r.status_code}: {r.text}")
        return r.json()

    status = call("GET", "/api/system/status")
    print(f"[1] API up. LLM mode: {status['llm']['mode']}, embeddings: {status['embeddings']['provider']}, "
          f"jobs: {status['job_backend']}, knowledge base: {status['knowledge_base']['chunks']} chunks")

    job = call("POST", "/api/incidents/simulate", json={"fault_type": a.fault, "service": a.service,
                                                        "duration_minutes": a.duration, "intensity": a.intensity})
    print(f"[2] Simulation job {job['id']} queued: {a.fault} on {a.service}")
    seen = 0
    while True:
        job = call("GET", f"/api/jobs/{job['id']}")
        for line in job["logs"][seen:]:
            if line["level"] != "debug":
                print(f"    {line['message']}")
        seen = len(job["logs"])
        if job["status"] in ("succeeded", "failed"):
            break
        time.sleep(1)
    if job["status"] == "failed":
        sys.exit(f"Simulation failed: {job['error']}")
    iid = job["result"].get("matched_incident_id")
    if not iid:
        sys.exit("No incident matched the injected fault (missed detection). Try a higher --intensity.")

    inc = call("GET", f"/api/incidents/{iid}")
    print(f"[3] {inc['number']} {inc['severity'].upper()}: {inc['title']}")
    rc = call("GET", f"/api/incidents/{iid}/root-cause")
    print(f"[4] Root-cause ranking ({rc['model_name']}; {rc['note']})")
    for pr in rc["predictions"][:3]:
        print(f"    #{pr['rank']} {pr['service']:22s} score {pr['score']:.3f}  {pr['explanation'][:110]}")
    rep = call("POST", f"/api/incidents/{iid}/investigate")
    print(f"[5] Investigation report ({rep['mode']}, {rep['provider']}/{rep['model']}); "
          f"validation passed: {rep['validation']['passed']}; evidence items: {len(rep['evidence'])}")
    print(f"    {rep['report']['summary'][:300]}")
    ans = call("POST", f"/api/incidents/{iid}/chat", json={"message": f"Why was {rc['predictions'][0]['service']} ranked first?"})
    print(f"[6] Follow-up answer ({ans['mode']}), {len(ans['answer']['evidence_refs'])} evidence reference(s):")
    print("    " + ans["answer"]["content"][:500].replace("\n", "\n    "))
    print(f"\nOpen http://localhost:5173/incidents/{iid} to see it in the UI.")


if __name__ == "__main__":
    main()
