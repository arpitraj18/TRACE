# Testing

Run all tests from `backend/` with `pytest`. Default: in-memory SQLite, mock LLM and embeddings, inline jobs (no services, no keys, about 4 s). Set `TEST_DATABASE_URL` (and optionally `TEST_REDIS_URL`) to run the identical suite against PostgreSQL + pgvector and Redis. Both configurations pass (64 + 1 skipped on SQLite, 65 on PostgreSQL).

| File | Kind | What it verifies |
|---|---|---|
| `test_simulator.py` | unit | Same seed → identical data; normal runs have no labels; DB exhaustion saturates the pool and propagates to the caller; every fault type labels exactly its root; spans form valid trees; invalid fault specs are rejected |
| `test_anomaly_detection.py` | unit / ML | z-score flags an injected HTTP-500 spike and explains it with `error_rate`; no flags without history; Isolation Forest scores faults higher, round-trips through save/load; unknown services are not scored |
| `test_correlation.py` | unit | Dependent services group together; distant anomalies split; singletons dropped; unrelated services need a shared trace; log signatures ignore numbers; severity rules |
| `test_root_cause.py` | unit / ML | Top-k, MRR and random-expectation formulas; transitive dependents; features describe root vs victim correctly; the trained model ranks an injected root first; a model trains on a tiny table and survives save/load; baselines and explanations |
| `test_ml_evaluation.py` | ML integrity | Train/test/stress splits are disjoint and cover all scenarios (no leakage); stored results are well-formed and beat random |
| `test_database.py` | integration | Services seeded with dependencies; timestamps round-trip as UTC (input in IST); duplicate samples ignored; embeddings stored with configured dimension; knowledge base has runbooks and postmortems |
| `test_retrieval.py` | integration | Front matter and heading-aware chunking; overlap across chunk boundaries; deterministic mock embeddings; hybrid search ranks the DB-exhaustion runbook first; doc-type filter and per-document cap; re-ingestion is idempotent |
| `test_genai.py` | GenAI | Mock report labelled and grounded; validator removes invented refs, relabels uncited facts, overrides a wrong leading candidate, flags unknown services and overconfident language; Anthropic request format; LLM path validated end-to-end with a mocked HTTP response; LLM failure falls back to the labelled template; chat flags invented references; mock chat answers cite evidence |
| `test_api.py` | API | Health/status; simulation creates an incident whose top-1 matches ground truth; CI-style job steps; validation errors (400/404/422); list filters, search, detail, timeline, evidence; root-cause endpoint states scores are not probabilities; investigation workflow trace; resolving indexes the incident as history; chat history; anomalies, telemetry, ingestion validation, dashboard, knowledge search, evaluation |
| `test_jobs.py` | unit | Job success/failure recorded with step status; Redis store round trip (when `TEST_REDIS_URL` is set) |

## How external APIs are mocked

`test_genai.py` sets `LLM_PROVIDER=anthropic` with a fake key via `monkeypatch` and replaces `httpx.post` with a function returning a canned `httpx.Response`. The real request-building and response-parsing code runs; only the network is replaced. Adversarial responses (invented references, wrong leading candidate, HTTP 500) prove the safety checks work.
