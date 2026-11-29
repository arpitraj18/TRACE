# GenAI and RAG in TRACE

## 1. The rule that shapes everything

**Machine learning decides; the language model explains.** The anomaly detectors and XGBoost produce the findings. The LLM's job is to explain those findings in plain language, connect them to runbooks and past incidents, and suggest what to check. It is never allowed to assert a different root cause as fact, and it cannot cite anything that is not in the evidence list.

## 2. Concepts from the basics

**Large language model (LLM).** A model trained to continue text. It writes fluent explanations but can "hallucinate": produce confident statements with no basis. Everything below exists to limit that risk.

**Embedding.** A list of numbers (TRACE uses 1536) that represents the meaning of a text. An embedding model is trained so that texts with similar meaning get vectors pointing in similar directions. "Connection pool exhausted" and "no free database connections" share few words but get similar vectors.

**Vector (cosine) similarity.** The cosine of the angle between two vectors: 1 means same direction (very similar meaning), 0 means unrelated. pgvector computes cosine *distance* (1 − similarity) with the `<=>` operator, and an HNSW index finds the nearest vectors quickly without comparing against every row.

**Full-text search.** PostgreSQL turns text into normalised word stems (`to_tsvector`) and matches query terms (`to_tsquery`), ranking by how often and how closely the terms appear. It is exact where embeddings are fuzzy, which matters for terms such as `OOMKilled` or a service name.

**RAG (retrieval-augmented generation).** Instead of trusting what the LLM remembers, first *retrieve* relevant documents from your own knowledge base and put them in the prompt, then ask the LLM to answer *using them*. Answers become specific to your system and can cite sources.

**LangGraph.** A library for writing an AI workflow as a graph of steps. Each step (node) is a normal Python function that reads a shared state dictionary and returns the keys it changes; edges say which step runs next. TRACE's graph is a fixed line of five steps, which keeps it deterministic and easy to explain.

## 3. Pipeline stages

### Stage 1: Document ingestion
`data/runbooks/*.md` (9 manually authored runbooks) and `data/runbooks/postmortems/*.md` (5 fictional postmortems, labelled as fictional) have a small header (`title`, `type`, `services`). `app/genai/rag/knowledge.py` reads them; documents whose content and embedding provider are unchanged are skipped (SHA-256 hash), so re-ingestion is cheap. When an incident is **resolved**, TRACE writes it as a new `incident` document, so future investigations can find it as history.

### Stage 2: Chunking
Documents are first split at markdown headings (sections are natural topics), then long sections are cut with a sliding window: **chunk size** 800 characters (roughly 150 words: small enough to be about one thing, large enough to keep context) and **overlap** 150 characters (the end of one chunk is repeated at the start of the next so a sentence cut at a boundary still appears whole somewhere). Each chunk stores its document, index, heading, content, metadata and embedding. The 14 documents produce 65 chunks.

### Stage 3: Embeddings
`app/genai/embeddings/providers.py`:
* `OpenAICompatibleEmbedder`: POST to `{EMBEDDING_BASE_URL}/embeddings`; requests exactly `EMBEDDING_DIM` dimensions from `text-embedding-3-*` models; checks the returned size.
* `HashingEmbedder` (**mock**): hashes words and word pairs into a 1536-dimension vector. Free and deterministic but **lexical**: it only matches shared words. The UI labels it.
The text embedded is `title + heading + content`, which gives each chunk context.

### Stage 4: Vector storage
`document_chunks.embedding` is `vector(1536)` with an HNSW index using cosine distance, plus a GIN full-text index on `heading || ' ' || content`.

### Stage 5: Hybrid retrieval
`app/genai/retrieval/hybrid.py` runs both searches (top 20 each), then merges them with **Reciprocal Rank Fusion**:

score(chunk) = Σ over both lists of 1 / (60 + rank)

RRF only uses ranks, so the cosine similarity and full-text score never have to be put on the same scale. At most two chunks per document are kept for variety. Runbooks and history (postmortems + resolved incidents) are retrieved separately so both are always represented. The Documentation page has a "Test retrieval" tab that shows each hit's vector rank, keyword rank and fused score.

## 4. Evidence

`app/genai/rag/evidence.py` builds a numbered list from the database (deterministic code, no LLM):

| Prefix | Kind | Example |
|---|---|---|
| E | observed metric fact | "payment-service db_connections peaked at 50.0 at 22:11:30 UTC versus a pre-incident mean of 20.1 (18.4 standard deviations)" |
| L | observed log line (copied, deduplicated with counts) | `ERROR payment-service: "Timeout acquiring DB connection from pool (size=50, waiting=129)" (similar lines: 14)` |
| T | observed failing trace | "Trace 1a2b… has 3 failing spans; failing services: payment-service, order-service" |
| G | observed deployment | "Deployment v2.4.1 of payment-service at 22:05:00 UTC" |
| P | ML prediction | "Rank 1: payment-service with ranking score 0.941 (not a calibrated probability)…" |
| D | retrieved runbook chunk | "Database connection pool exhaustion / Investigation steps: …" |
| H | retrieved history | "Postmortem: checkout failures caused by payment database pool exhaustion / Lessons: …" |

## 5. The LangGraph workflow

`app/genai/workflows/investigation.py`

1. **load_context**: load the incident, its services and predictions; run root-cause ranking if missing.
2. **retrieve**: build a query from title, symptoms, services and the leading candidate; hybrid-search runbooks and history (excluding the incident's own record).
3. **prepare_evidence**: build the numbered evidence list.
4. **generate_report**: with an LLM, send strict rules plus the evidence and ask for one JSON object; without one (or if the call fails), build the deterministic template report, labelled "MOCK MODE".
5. **validate**: check and repair the report, then store it with its evidence, validation result and per-node timings.

## 6. Report structure and statement categories

Sections: summary, what happened, leading candidate + why ranked first, supporting evidence, historical incidents, runbook references, alternative explanations, recommended steps, uncertainties. Every statement is `{text, category, refs}` with category:

* **observed**: directly in telemetry/logs/traces/deployments (must cite E/L/T/G/H)
* **ml_prediction**: produced by the detector or ranking model (cites P)
* **hypothesis**: an unverified interpretation, hedged
* **action**: a suggested step (usually cites D)

## 7. Grounding validation (what is checked and repaired)

| Check | Action when it fails |
|---|---|
| Required sections present | Missing sections added empty; reported |
| References exist | Unknown IDs removed; listed in warnings |
| Observed facts cite observed evidence | Statement relabelled as hypothesis and marked |
| Valid categories | Invalid categories become hypothesis |
| Leading candidate = model's top-1 | **Replaced** with the model's top-1; the LLM's view can only appear as an alternative explanation |
| Service names exist | Unknown names reported |
| No overconfident wording in non-observed statements | Flagged ("definitely", "is the root cause", "confirmed root cause"…) |

These checks reduce hallucination risk; they do not guarantee that every sentence is true. For example, an LLM could cite a real ID while slightly misreading it. The report's evidence list lets a reader check every claim.

## 8. Follow-up questions

`POST /api/incidents/{id}/chat` keeps one conversation per incident. Each question triggers a fresh retrieval (question + incident title + leading candidate), rebuilds the evidence, and sends the last six messages plus the evidence to the LLM, which must cite IDs inline like `[E2]`. Citations of IDs that do not exist are replaced by `[E77: unknown reference removed]`, and an answer without any valid citation is marked **ungrounded** in the UI. In mock mode, answers are selected by question intent (why ranked / evidence / similar incidents / affected services / next steps / causes) and begin with "Mock response (template-based, no LLM was called)."

## 9. Mock mode

When `LLM_PROVIDER=mock` or no key is set, everything still runs: detection, incidents, ranking, retrieval (with lexical embeddings) and template reports. The Settings page states why mock mode is active, every mock report shows a notice, and every mock chat answer starts with a disclaimer.

## 10. Providers

* `anthropic`: POST `https://api.anthropic.com/v1/messages` with `x-api-key` and `anthropic-version: 2023-06-01`.
* `openai`: POST `{LLM_BASE_URL}/chat/completions` with a bearer token; works with any OpenAI-compatible provider.
Both are implemented with `httpx` in about 60 lines (`app/genai/providers/llm.py`). Request formats are covered by tests with mocked HTTP; a live call was not made during development (no key was available), so verify your first real report.
