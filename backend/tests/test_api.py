"""HTTP API: contracts, status codes, validation and the end-to-end incident workflow."""
from datetime import datetime, timezone

from tests.conftest import wait_for_job


def test_health_and_status(client):
    assert client.get("/api/health").json() == {"status": "ok"}
    st = client.get("/api/system/status").json()
    assert st["llm"]["mode"] == "mock" and st["embeddings"]["mode"] == "mock"
    assert st["models"]["isolation_forest"]["loaded"] and st["models"]["root_cause"]["loaded"]
    assert st["knowledge_base"]["chunks"] > 0


def test_simulation_creates_incident_with_correct_ground_truth(client, simulated_incident):
    assert simulated_incident["matched_incident_id"]
    assert simulated_incident["predicted_top_service"] == "payment-service"
    assert simulated_incident["top1_correct"] is True
    runs = client.get("/api/simulations").json()
    assert runs[0]["fault_type"] == "db_connection_exhaustion" and runs[0]["status"] == "completed"


def test_simulation_job_exposes_ci_style_steps(client):
    r = client.post("/api/incidents/simulate", json={"fault_type": "none", "duration_minutes": 2, "seed": 5})
    job = wait_for_job(client, r.json()["id"])
    assert job["status"] == "succeeded"
    assert [s["name"] for s in job["steps"]][:3] == ["Plan simulation window", "Generate telemetry",
                                                      "Ingest telemetry"]
    assert all(s["status"] == "succeeded" for s in job["steps"])


def test_simulation_validation(client):
    assert client.post("/api/incidents/simulate", json={"fault_type": "cpu_spike"}).status_code == 400
    assert client.post("/api/incidents/simulate", json={"fault_type": "cpu_spike",
                                                        "service": "nope"}).status_code == 404
    bad = client.post("/api/incidents/simulate", json={"fault_type": "meteor", "service": "auth-service"})
    assert bad.status_code == 422 and bad.json()["errors"]


def test_incident_list_filters_and_detail(client, simulated_incident):
    iid = simulated_incident["matched_incident_id"]
    page = client.get("/api/incidents", params={"status": "open", "sort": "severity"}).json()
    assert page["total"] >= 1 and {"items", "total", "page", "page_size"} <= set(page)
    assert client.get("/api/incidents", params={"service": "payment-service"}).json()["total"] >= 1
    assert client.get("/api/incidents", params={"q": f"INC-{iid:04d}"}).json()["items"][0]["id"] == iid
    d = client.get(f"/api/incidents/{iid}").json()
    assert d["number"] == f"INC-{iid:04d}" and d["simulated"] is True
    assert d["ground_truth"]["target_service"] == "payment-service"
    assert d["predictions"][0]["rank"] == 1
    kinds = [e["kind"] for e in d["timeline"]]
    assert "detected" in kinds and "rca" in kinds
    assert d["evidence"]["dependencies"] and d["evidence"]["logs"]
    assert client.get("/api/incidents/999999").status_code == 404


def test_root_cause_endpoints(client, simulated_incident):
    iid = simulated_incident["matched_incident_id"]
    rc = client.post(f"/api/incidents/{iid}/analyze").json()
    assert rc["scores_are_probabilities"] is False
    assert rc["predictions"][0]["service"] == "payment-service"
    assert "time_since_first_anomaly_s" in rc["feature_descriptions"]


def test_investigation_mock_mode(client, simulated_incident):
    iid = simulated_incident["matched_incident_id"]
    rep = client.post(f"/api/incidents/{iid}/investigate").json()
    assert rep["mode"] == "mock" and "MOCK MODE" in rep["report"]["notice"]
    assert rep["validation"]["passed"]
    assert [t["node"] for t in rep["workflow_trace"]] == ["load_context", "retrieve", "prepare_evidence",
                                                          "generate_report", "validate"]
    prefixes = {e["id"][0] for e in rep["evidence"]}
    assert {"E", "L", "P", "D"} <= prefixes
    assert client.get(f"/api/incidents/{iid}/investigation").json()["id"] == rep["id"]


def test_resolving_indexes_incident_as_history(client, simulated_incident):
    iid = simulated_incident["matched_incident_id"]
    r = client.patch(f"/api/incidents/{iid}", json={"status": "resolved"})
    assert r.status_code == 200 and r.json()["status"] == "resolved"
    docs = client.get("/api/runbooks", params={"doc_type": "incident"}).json()
    assert any(d["slug"] == f"incident-{iid}" for d in docs)
    assert client.get("/api/incidents", params={"status": "closed"}).json()["total"] >= 1
    client.patch(f"/api/incidents/{iid}", json={"status": "open"})
    assert client.patch(f"/api/incidents/{iid}", json={"status": "done"}).status_code == 422


def test_chat_history_is_kept(client, simulated_incident):
    iid = simulated_incident["matched_incident_id"]
    client.post(f"/api/incidents/{iid}/chat", json={"message": "What evidence supports this?"})
    msgs = client.get(f"/api/incidents/{iid}/chat").json()
    assert len(msgs) >= 2 and msgs[-1]["role"] == "assistant"
    assert client.post(f"/api/incidents/{iid}/chat", json={"message": ""}).status_code == 422


def test_anomaly_endpoints(client, simulated_incident):
    iid = simulated_incident["matched_incident_id"]
    page = client.get("/api/anomalies", params={"incident_id": iid}).json()
    assert page["total"] > 0
    a = client.get(f"/api/anomalies/{page['items'][0]['id']}").json()
    assert a["method"] == "isolation_forest" and set(a["metric_values"]) >= {"cpu_usage", "latency_ms"}
    det = client.post("/api/anomalies/detect", json={"minutes": 30, "correlate": False}).json()
    assert det["samples_scored"] > 0


def test_telemetry_endpoints_and_ingest(client, simulated_incident):
    assert len(client.get("/api/telemetry/services").json()) == 6
    svc = client.get("/api/telemetry/services/payment-service").json()
    assert svc["dependents"] == ["order-service"]
    assert client.get("/api/telemetry", params={"service": "payment-service", "page_size": 5}).json()["items"]
    assert client.get("/api/telemetry/logs", params={"severity": "ERROR"}).json()["total"] > 0
    span = client.get("/api/telemetry/traces", params={"page_size": 1}).json()["items"][0]
    trace = client.get("/api/telemetry/traces", params={"trace_id": span["trace_id"]}).json()
    assert trace["total"] >= 2
    ts = datetime(2021, 1, 1, tzinfo=timezone.utc).isoformat()
    good = {"metrics": [{"timestamp": ts, "service": "auth-service", "cpu_usage": 20, "memory_usage": 40,
                         "latency_ms": 30, "error_rate": 0.2, "request_count": 800, "db_connections": 10}],
            "logs": [{"timestamp": ts, "service": "auth-service", "severity": "INFO", "message": "ok"}]}
    r = client.post("/api/telemetry/ingest", json=good)
    assert r.status_code == 201 and r.json()["accepted"]["metrics"] == 1
    bad_service = {"metrics": [{**good["metrics"][0], "service": "ghost-service"}]}
    assert client.post("/api/telemetry/ingest", json=bad_service).status_code == 400
    out_of_range = {"metrics": [{**good["metrics"][0], "cpu_usage": 140}]}
    assert client.post("/api/telemetry/ingest", json=out_of_range).status_code == 422


def test_dashboard_and_knowledge_endpoints(client, simulated_incident):
    s = client.get("/api/dashboard/summary").json()
    assert s["services_monitored"] == 6 and s["data_through"]
    m = client.get("/api/dashboard/metrics", params={"minutes": 30}).json()
    assert m["points"] and "latency_avg_ms" in m["points"][0]
    assert len(client.get("/api/dashboard/service-health").json()) == 6
    assert client.get("/api/dashboard/activity").json()
    hits = client.post("/api/runbooks/search", json={"query": "connection pool exhausted"}).json()
    assert hits["embeddings_are_mock"] is True and hits["hits"]
    doc = client.get(f"/api/runbooks/{hits['hits'][0]['slug']}").json()
    assert doc["content"]
    assert client.get("/api/runbooks/does-not-exist").status_code == 404
    assert len(client.get("/api/simulations/fault-types").json()) == 7


def test_evaluation_endpoint_serves_real_results(client):
    r = client.get("/api/evaluation")
    if r.status_code == 404:
        return  # results not generated in this checkout
    assert "root_cause" in r.json() and "anomaly_detection" in r.json()
