"""Investigation report: generation (LLM or mock template) and grounding validation."""
from __future__ import annotations

import json
import re
from typing import Any

from app.genai.providers.llm import LLMClient
from app.genai.rag.evidence import EvidenceBundle

SECTIONS = ["summary", "what_happened", "leading_candidate", "supporting_evidence", "historical_incidents",
            "runbook_references", "alternative_explanations", "recommended_steps", "uncertainties"]
CATEGORIES = {"observed", "ml_prediction", "hypothesis", "action"}
MOCK_NOTICE = ("MOCK MODE: this report was assembled by a deterministic template from the evidence below. "
               "No language model was called. Configure LLM_PROVIDER and LLM_API_KEY for AI-written reports.")

SYSTEM_PROMPT = """You are TRACE's incident investigation assistant for software engineers.
You explain the output of a monitoring and machine-learning pipeline. You do NOT decide the root cause yourself.

Rules you must follow:
1. Use ONLY the numbered evidence provided. Never invent logs, metrics, traces, incidents, runbooks or events.
2. Every statement needs a "category":
   - "observed": a fact directly visible in telemetry, logs, traces or deployments (cite E#, L#, T# or G# IDs).
   - "ml_prediction": something the anomaly detector or root-cause model produced (cite P# IDs).
   - "hypothesis": your own interpretation; phrase it with hedging words such as "may", "likely", "could".
   - "action": a recommended investigation or remediation step (cite D# runbook IDs where relevant).
3. Cite evidence IDs in each statement's "refs" list. Only use IDs that appear in the evidence.
4. The leading root-cause candidate MUST be the service ranked first by the root-cause model (P-evidence,
   rank 1). Explain why the model ranked it first using its features. If you think the evidence points
   elsewhere, say so under alternative_explanations as a hypothesis.
5. Ranking scores are NOT probabilities. Never present a prediction as confirmed.
6. If evidence is missing or weak, say so in "uncertainties".

Respond with ONE JSON object and nothing else (no markdown fences), with exactly these keys:
{
  "summary": "2-3 sentence plain-English summary",
  "what_happened": [{"text": "...", "category": "...", "refs": ["E1"]}],
  "leading_candidate": {"service": "<service ranked first>",
                        "why_ranked_first": [{"text": "...", "category": "ml_prediction", "refs": ["P2"]}]},
  "supporting_evidence": [{"text": "...", "category": "observed", "refs": ["E2", "L1"]}],
  "historical_incidents": [{"text": "...", "category": "observed", "refs": ["H1"]}],
  "runbook_references": [{"text": "...", "category": "action", "refs": ["D1"]}],
  "alternative_explanations": [{"text": "...", "category": "hypothesis", "refs": []}],
  "recommended_steps": [{"text": "...", "category": "action", "refs": ["D1"]}],
  "uncertainties": [{"text": "...", "category": "hypothesis", "refs": []}]
}"""


def stmt(text: str, category: str, refs: list[str]) -> dict[str, Any]:
    return {"text": text, "category": category, "refs": refs}


def user_prompt(bundle: EvidenceBundle, incident_header: str) -> str:
    return (f"{incident_header}\n\nEVIDENCE (cite by ID):\n{bundle.to_prompt()}\n\n"
            "Write the investigation report as specified.")


def parse_json(text: str) -> dict[str, Any]:
    cleaned = re.sub(r"^```(?:json)?|```$", "", text.strip(), flags=re.MULTILINE).strip()
    start, end = cleaned.find("{"), cleaned.rfind("}")
    if start == -1 or end == -1:
        raise ValueError("model output did not contain a JSON object")
    return json.loads(cleaned[start: end + 1])


def generate_with_llm(llm: LLMClient, bundle: EvidenceBundle, header: str) -> dict[str, Any]:
    raw = llm.complete(SYSTEM_PROMPT, [{"role": "user", "content": user_prompt(bundle, header)}])
    return parse_json(raw)


def generate_mock(bundle: EvidenceBundle, header: str) -> dict[str, Any]:
    """Template report built only from evidence: honest, deterministic, clearly labelled."""
    E, L, T, G, P = (bundle.by_prefix(x) for x in "ELTGP")
    D, H = bundle.by_prefix("D"), bundle.by_prefix("H")
    ranks = [p for p in P if p.data.get("rank")]
    top = ranks[0] if ranks else None
    detector = next((p for p in P if not p.data.get("rank")), None)
    report: dict[str, Any] = {"notice": MOCK_NOTICE}
    report["summary"] = (
        f"{header.splitlines()[0].rstrip('.')}. {len(bundle.services)} service(s) behaved anomalously. "
        + (f"The root-cause model ranks {top.data['service']} first (ranking score {top.data['score']:.3f}); "
           "this is a model prediction, not a confirmed cause." if top else "No root-cause ranking is available yet.")
    )
    report["what_happened"] = ([stmt(detector.text, "ml_prediction", [detector.id])] if detector else []) + \
        [stmt(e.text, "observed", [e.id]) for e in E[:4]]
    why = []
    if top:
        why.append(stmt(top.text, "ml_prediction", [top.id]))
        for f, c in sorted(top.data["contributions"].items(), key=lambda kv: -kv[1])[:3]:
            if c > 0:
                desc = top.data.get("feature_descriptions", {}).get(f, f)
                why.append(stmt(f"Feature {f} = {top.data['features'].get(f, 0):.2f} raised the score by {c:+.2f} "
                                f"(log-odds). Meaning: {desc}", "ml_prediction", [top.id]))
    report["leading_candidate"] = {"service": top.data["service"] if top else None, "why_ranked_first": why}
    report["supporting_evidence"] = [stmt(x.text, "observed", [x.id]) for x in (L[:4] + T[:2] + G[:2])]
    report["historical_incidents"] = [stmt(f"Possibly related: {h.data['title']} ({h.data['heading'] or 'overview'}).",
                                           "observed", [h.id]) for h in H[:3]]
    report["runbook_references"] = [stmt(f"{d.data['title']}: section \"{d.data['heading'] or 'Introduction'}\".",
                                         "action", [d.id]) for d in D[:4]]
    report["alternative_explanations"] = [
        stmt(f"{p.data['service']} is ranked {p.data['rank']} (score {p.data['score']:.3f}); it may be the "
             "origin if the leading candidate's symptoms are themselves caused by a dependency.",
             "hypothesis", [p.id]) for p in ranks[1:3]
    ]
    steps = []
    if top:
        steps.append(stmt(f"Inspect {top.data['service']} dashboards and logs around the first anomaly; confirm "
                          "or reject the model's ranking with direct evidence.", "action", [top.id]))
    for d in D[:3]:
        steps.append(stmt(f"Follow \"{d.data['heading'] or d.data['title']}\" in {d.data['title']}.", "action", [d.id]))
    report["recommended_steps"] = steps
    unc = [stmt("This report is template-generated (mock mode); it lists evidence but does not interpret it.",
                "hypothesis", [])]
    if not L:
        unc.append(stmt("No warning or error logs were found for the involved services.", "hypothesis", []))
    if not D:
        unc.append(stmt("No relevant runbook was retrieved; the knowledge base may be empty.", "hypothesis", []))
    report["uncertainties"] = unc
    return report


SERVICE_RE = re.compile(r"\b([a-z]+-service)\b")
OVERCONFIDENT = re.compile(r"\b(definitely|certainly|undoubtedly|confirmed root cause|is the root cause|"
                           r"proves that|without doubt)\b", re.IGNORECASE)


def _statements(report: dict[str, Any]) -> list[tuple[str, dict[str, Any]]]:
    out = []
    for key in SECTIONS:
        val = report.get(key)
        if key == "leading_candidate" and isinstance(val, dict):
            out += [(key, s) for s in val.get("why_ranked_first", []) if isinstance(s, dict)]
        elif isinstance(val, list):
            out += [(key, s) for s in val if isinstance(s, dict)]
    return out


def validate(report: dict[str, Any], bundle: EvidenceBundle, known_services: set[str]) -> dict[str, Any]:
    """Check grounding; repair what can be repaired; report everything that was changed."""
    checks: list[dict[str, Any]] = []
    warnings: list[str] = []
    ids = bundle.ids()

    missing = [k for k in SECTIONS if k not in report]
    for k in missing:
        report[k] = {"service": None, "why_ranked_first": []} if k == "leading_candidate" else ([] if k != "summary" else "")
    checks.append({"name": "required_sections", "passed": not missing,
                   "detail": f"missing: {missing}" if missing else "all sections present"})

    unknown_refs, uncited_obs, bad_cat = [], 0, 0
    for section, s in _statements(report):
        refs = [str(r) for r in s.get("refs", []) if isinstance(r, (str, int))]
        valid = [r for r in refs if r in ids]
        unknown_refs += [r for r in refs if r not in ids]
        s["refs"] = valid
        if s.get("category") not in CATEGORIES:
            bad_cat += 1
            s["category"] = "hypothesis"
        if s["category"] == "observed" and not any(r[0] in "ELTGH" for r in valid):
            uncited_obs += 1
            s["category"] = "hypothesis"
            s["downgraded"] = True
    if unknown_refs:
        warnings.append(f"Removed {len(unknown_refs)} reference(s) to evidence that does not exist: "
                        f"{sorted(set(unknown_refs))}")
    checks.append({"name": "references_exist", "passed": not unknown_refs,
                   "detail": f"{len(unknown_refs)} unknown reference(s) removed"})
    if uncited_obs:
        warnings.append(f"{uncited_obs} statement(s) labelled 'observed' had no observed evidence and were "
                        "relabelled as hypotheses")
    checks.append({"name": "observed_facts_cited", "passed": uncited_obs == 0,
                   "detail": f"{uncited_obs} uncited 'observed' statement(s)"})
    checks.append({"name": "valid_categories", "passed": bad_cat == 0, "detail": f"{bad_cat} invalid categories"})

    lead = report.get("leading_candidate") or {}
    proposed = lead.get("service")
    agrees = bundle.top_candidate is None or proposed == bundle.top_candidate
    if not agrees:
        warnings.append(f"Report proposed '{proposed}' as leading candidate; replaced with the root-cause "
                        f"model's top-ranked service '{bundle.top_candidate}'")
        lead["service"] = bundle.top_candidate
        report["leading_candidate"] = lead
    checks.append({"name": "leading_candidate_matches_model", "passed": agrees,
                   "detail": f"model top-1: {bundle.top_candidate}; report: {proposed}"})

    text_blob = json.dumps(report)
    unknown_services = sorted(set(SERVICE_RE.findall(text_blob)) - known_services)
    if unknown_services:
        warnings.append(f"Report mentions unknown services: {unknown_services}")
    checks.append({"name": "services_exist", "passed": not unknown_services,
                   "detail": f"unknown: {unknown_services}" if unknown_services else "all service names valid"})

    overconfident = [s["text"] for _, s in _statements(report)
                     if s.get("category") != "observed" and OVERCONFIDENT.search(s.get("text", ""))]
    if overconfident:
        warnings.append(f"{len(overconfident)} non-observed statement(s) use overconfident language")
    checks.append({"name": "no_overconfident_language", "passed": not overconfident,
                   "detail": f"{len(overconfident)} flagged statement(s)"})

    cited = {r for _, s in _statements(report) for r in s.get("refs", [])}
    return {"passed": all(c["passed"] for c in checks), "checks": checks, "warnings": warnings,
            "cited_evidence": sorted(cited), "evidence_count": len(ids)}
