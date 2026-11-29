"""RAG report generation, grounding validation, LLM integration (HTTP mocked) and chat."""
import json

import httpx
import pytest

from app.core.config import get_settings
from app.genai.providers import llm as llm_mod
from app.genai.rag import chat as chat_mod
from app.genai.rag.evidence import EvidenceBundle, EvidenceItem
from app.genai.rag.report import generate_mock, parse_json, validate

SERVICES = {"payment-service", "order-service", "auth-service"}


def bundle() -> EvidenceBundle:
    items = [
        EvidenceItem("E1", "observed", "telemetry:payment-service", "payment-service db_connections peaked at 50"),
        EvidenceItem("L1", "observed", "logs:payment-service", "ERROR pool exhausted"),
        EvidenceItem("P1", "ml_prediction", "anomaly-detection", "detector flagged 10 samples"),
        EvidenceItem("P2", "ml_prediction", "root-cause", "Rank 1: payment-service",
                     {"service": "payment-service", "rank": 1, "score": 0.9,
                      "features": {"db_connections_dev": 12.0}, "contributions": {"db_connections_dev": 1.2}}),
        EvidenceItem("D1", "document", "database-connection-exhaustion#0", "runbook text",
                     {"title": "DB pool", "heading": "Symptoms", "slug": "database-connection-exhaustion"}),
    ]
    return EvidenceBundle(1, items, sorted(SERVICES), "payment-service", "xgboost", "q")


def test_mock_report_is_labelled_and_fully_grounded():
    rep = generate_mock(bundle(), "Header line")
    assert "MOCK MODE" in rep["notice"]
    result = validate(rep, bundle(), SERVICES)
    assert result["passed"], result
    assert rep["leading_candidate"]["service"] == "payment-service"


def test_validator_repairs_and_reports_ungrounded_output():
    rep = {
        "summary": "s",
        "what_happened": [{"text": "pool hit 50", "category": "observed", "refs": ["E1", "E99"]},
                          {"text": "traffic doubled", "category": "observed", "refs": []}],
        "leading_candidate": {"service": "order-service", "why_ranked_first": []},
        "supporting_evidence": [], "historical_incidents": [], "runbook_references": [],
        "alternative_explanations": [{"text": "This is definitely the root cause", "category": "hypothesis",
                                      "refs": []}],
        "recommended_steps": [{"text": "check ghost-service", "category": "action", "refs": ["D1"]}],
        "uncertainties": [],
    }
    result = validate(rep, bundle(), SERVICES)
    assert not result["passed"]
    assert rep["what_happened"][0]["refs"] == ["E1"]              # invented reference removed
    assert rep["what_happened"][1]["category"] == "hypothesis"     # uncited "fact" downgraded
    assert rep["leading_candidate"]["service"] == "payment-service"  # LLM cannot overrule the model
    failed = {c["name"] for c in result["checks"] if not c["passed"]}
    assert failed == {"references_exist", "observed_facts_cited", "leading_candidate_matches_model",
                      "services_exist", "no_overconfident_language"}


def test_parse_json_accepts_fenced_output():
    assert parse_json('```json\n{"a": 1}\n```') == {"a": 1}
    with pytest.raises(ValueError):
        parse_json("no json here")


@pytest.fixture()
def fake_llm(monkeypatch):
    """Pretend an API key is configured and intercept the HTTP call (no network, no cost)."""
    s = get_settings()
    monkeypatch.setattr(s, "llm_provider", "anthropic")
    monkeypatch.setattr(s, "llm_api_key", "test-key")
    calls = []

    def install(text: str | None = None, status: int = 200):
        def fake_post(url, headers=None, json=None, timeout=None):
            calls.append({"url": url, "headers": headers, "json": json})
            req = httpx.Request("POST", url)
            if status != 200:
                return httpx.Response(status, request=req, text="upstream error")
            return httpx.Response(200, request=req, json={"content": [{"type": "text", "text": text}]})
        monkeypatch.setattr(llm_mod.httpx, "post", fake_post)
        return calls
    return install


def test_anthropic_request_format(fake_llm):
    calls = fake_llm("hello")
    out = llm_mod.get_llm().complete("sys", [{"role": "user", "content": "hi"}])
    assert out == "hello"
    assert calls[0]["url"].endswith("/v1/messages")
    assert calls[0]["headers"]["x-api-key"] == "test-key"
    assert calls[0]["json"]["system"] == "sys"


def test_investigation_with_llm_is_validated(client, simulated_incident, fake_llm):
    iid = simulated_incident["matched_incident_id"]
    fake = {"summary": "LLM summary", "what_happened": [{"text": "x", "category": "observed", "refs": ["E1", "Z9"]}],
            "leading_candidate": {"service": "auth-service", "why_ranked_first": []},
            "supporting_evidence": [], "historical_incidents": [], "runbook_references": [],
            "alternative_explanations": [], "recommended_steps": [], "uncertainties": []}
    fake_llm(json.dumps(fake))
    rep = client.post(f"/api/incidents/{iid}/investigate").json()
    assert rep["mode"] == "llm" and rep["provider"] == "anthropic"
    assert rep["report"]["what_happened"][0]["refs"] == ["E1"]
    assert rep["report"]["leading_candidate"]["service"] == simulated_incident["predicted_top_service"]
    assert not rep["validation"]["passed"]


def test_llm_failure_falls_back_to_labelled_template(client, simulated_incident, fake_llm):
    fake_llm(status=500)
    rep = client.post(f"/api/incidents/{simulated_incident['matched_incident_id']}/investigate").json()
    assert rep["mode"] == "mock" and "LLM call failed" in rep["report"]["notice"]


def test_chat_flags_invented_references(client, simulated_incident, fake_llm):
    fake_llm("Payment pool is saturated [E1] and see [E77].")
    r = client.post(f"/api/incidents/{simulated_incident['matched_incident_id']}/chat",
                    json={"message": "What happened?"}).json()
    assert r["mode"] == "llm"
    assert "[E77: unknown reference removed]" in r["answer"]["content"]
    assert [ref["id"] for ref in r["answer"]["evidence_refs"]] == ["E1"]
    assert r["answer"]["grounded"] is False


def test_mock_chat_answers_with_references(client, simulated_incident):
    iid = simulated_incident["matched_incident_id"]
    for q in ["Why was it ranked first?", "Have similar incidents happened before?", "What should I do next?",
              "Which services were affected?"]:
        r = client.post(f"/api/incidents/{iid}/chat", json={"message": q}).json()
        assert r["mode"] == "mock"
        assert r["answer"]["content"].startswith(chat_mod.MOCK_PREFIX)
        assert r["answer"]["evidence_refs"], q
