<div align="center">

# TRACE

**Intelligent incident detection and root cause analysis for multi-service applications**

[![CI](https://github.com/arpitraj18/TRACE/actions/workflows/ci.yml/badge.svg)](https://github.com/arpitraj18/TRACE/actions/workflows/ci.yml)
![Python](https://img.shields.io/badge/Python-3.12%20%7C%203.13-3776AB?logo=python&logoColor=white)
![FastAPI](https://img.shields.io/badge/FastAPI-0.165-009688?logo=fastapi&logoColor=white)
![React](https://img.shields.io/badge/React-18-20232A?logo=react&logoColor=61DAFB)
![PostgreSQL](https://img.shields.io/badge/PostgreSQL-16%20%2B%20pgvector-4169E1?logo=postgresql&logoColor=white)
![License](https://img.shields.io/badge/License-MIT-lightgrey)

[Live demo](https://trace-ui.onrender.com) · [Results](#25-results) · [Screenshots](#26-screenshots) · [Documentation](#29-documentation)

</div>

---

TRACE watches the telemetry of six services, detects unusual behaviour with machine learning, groups related anomalies into incidents, ranks the most likely root-cause service with XGBoost, and then uses retrieval-augmented generation (RAG) to write an evidence-grounded investigation report that an engineer can question further.

The guiding rule of the design: **machine learning decides, the language model explains.** The LLM never chooses the root cause; it explains the model's ranking using numbered evidence, and a validator rejects anything it cannot back up.

![Incident detail page](docs/screenshots/incident-detail.png)

> All telemetry in TRACE comes from a built-in simulator with controlled fault injection. Every number in this README was measured on that synthetic data, not on a production system.

---

## Contents

**Overview**
1. [Problem statement](#1-problem-statement)
2. [Key features](#2-key-features)
3. [Architecture](#3-architecture)
4. [Technology stack](#4-technology-stack)
5. [How it works](#5-how-it-works)

**Methodology**

6. [Telemetry simulator](#6-telemetry-simulator)
7. [Anomaly detection](#7-anomaly-detection)
8. [Incident correlation](#8-incident-correlation)
9. [Root-cause ranking](#9-root-cause-ranking)
10. [GenAI and RAG](#10-genai-and-rag)
11. [Database design](#11-database-design)

**Getting started**

12. [Repository structure](#12-repository-structure)
13. [Prerequisites](#13-prerequisites)
14. [Installation](#14-installation)
15. [Configuration](#15-configuration)
16. [Connecting a free LLM (Gemini)](#16-connecting-a-free-llm-gemini)
17. [Database setup](#17-database-setup)
18. [Running TRACE](#18-running-trace)
19. [Using TRACE](#19-using-trace)
20. [Dataset, training and evaluation](#20-dataset-training-and-evaluation)
21. [Running tests](#21-running-tests)
22. [Deployment](#22-deployment)
23. [Running everything with Docker](#23-running-everything-with-docker)
24. [API reference](#24-api-reference)

**Results and project information**

25. [Results](#25-results)
26. [Screenshots](#26-screenshots)
27. [Verification status](#27-verification-status)
28. [Limitations and future work](#28-limitations-and-future-work)
29. [Documentation](#29-documentation)
30. [Troubleshooting](#30-troubleshooting)
31. [License and author](#31-license-and-author)

---

## 1. Problem statement

Modern applications are built from many services that call one another. When one fails, the failure spreads: a payment service whose database connection pool is exhausted becomes slow, the order service that calls it starts timing out, and services further along receive fewer requests.

Monitoring tools show thousands of metrics, logs and traces, but an engineer still has to work out what happened, where it started, what else was affected, whether it has happened before and what to check next. The loudest service is often not the guilty one: in the example above, order-service shows the most errors, yet payment-service is the origin.

TRACE tests whether a small, explainable pipeline can:

- turn raw telemetry into a few meaningful incidents,
- rank the true origin first more often than simple rules of thumb, and
- explain its findings in plain language **without letting a language model invent the answer**.

## 2. Key features

| Area | What TRACE does |
|---|---|
| Telemetry | Simulates 6 services with metrics, logs, OpenTelemetry traces and deployments; 7 fault types with full ground truth |
| Detection | Rolling z-score detector and an Isolation Forest, compared experimentally |
| Correlation | Groups anomalies by time, dependencies, shared traces and similar error logs; every link is explainable |
| Root cause | XGBoost ranks every service per incident using 13 engineered features, with per-prediction feature contributions |
| GenAI | 5-step LangGraph workflow: load context, hybrid retrieval (pgvector + full-text), evidence, report, grounding validation |
| Grounding | Every statement is labelled *observed*, *ML prediction*, *hypothesis* or *action* and cites evidence IDs that are checked automatically |
| Free to run | Works with the Gemini API free tier, or fully offline in a clearly labelled mock mode |
| Interface | GitHub-inspired dark UI: overview, services, issue-style incidents, investigations, model insights, CI-style fault simulator |
| Engineering | FastAPI, PostgreSQL + pgvector, Redis job queue, 65 automated tests, Docker Compose, GitHub Actions |

## 3. Architecture

TRACE is a **modular monolith**: one FastAPI application with clearly separated internal modules, plus one small worker process for background jobs. The ML code works on pandas DataFrames and is shared by the offline training scripts and the live API, so training and serving cannot drift apart.

```mermaid
flowchart LR
    subgraph Sources
      SIM[Telemetry simulator<br/>6 services, 7 fault types<br/>OpenTelemetry spans]
      ING[POST /api/telemetry/ingest]
    end
    subgraph Backend["FastAPI backend (modular monolith)"]
      TS[Telemetry service]
      AD[Anomaly detection<br/>z-score + Isolation Forest]
      CO[Incident correlation]
      RC[Root-cause ranking<br/>XGBoost]
      subgraph GenAI["LangGraph investigation workflow"]
        L1[Load context] --> L2[Hybrid retrieval] --> L3[Prepare evidence] --> L4[Generate report] --> L5[Validate grounding]
      end
    end
    W[Worker<br/>simulation jobs]
    DB[(PostgreSQL<br/>+ pgvector)]
    R[(Redis)]
    LLM[[Gemini / OpenAI / Anthropic<br/>or labelled mock]]
    UI[React UI]

    SIM --> W --> TS
    ING --> TS --> DB
    TS --> AD --> CO --> RC --> DB
    RC --> L1
    L2 <--> DB
    L4 <--> LLM
    L5 --> DB
    W <--> R
    UI <-->|REST /api| Backend
```

Component diagrams, sequence diagrams and design decisions: [docs/architecture.md](docs/architecture.md).

## 4. Technology stack

| Layer | Technology |
|---|---|
| Backend | Python 3.12/3.13, FastAPI, Pydantic, SQLAlchemy 2, Uvicorn |
| Machine learning | scikit-learn (Isolation Forest), XGBoost, pandas, NumPy, joblib, matplotlib |
| GenAI | LangGraph; any OpenAI-compatible chat/embedding API (Gemini free tier tested) or Anthropic; pgvector; PostgreSQL full-text search |
| Data | PostgreSQL 16 + pgvector, Redis 7 |
| Telemetry | OpenTelemetry SDK, Python logging |
| Frontend | React 18, TypeScript, Vite, Recharts, Lucide icons |
| Infrastructure | Docker, Docker Compose, GitHub Actions; Render + Neon for free hosting |

## 5. How it works

1. **Generate.** The simulator produces 30-second samples for each service. A fault (for example DB pool exhaustion in payment-service) is injected and propagates to the services that call it.
2. **Store.** Metrics, logs, spans and deployments are written to PostgreSQL.
3. **Detect.** Both detectors score every sample; flagged samples become anomaly records.
4. **Correlate.** Related anomalies become one incident with a severity and a title.
5. **Rank.** XGBoost scores every service; the highest score is the *leading candidate*.
6. **Investigate** (on demand). LangGraph retrieves runbooks and past incidents, builds numbered evidence, asks the LLM for a structured report, and validates it.
7. **Ask.** Engineers ask follow-up questions; answers cite evidence IDs.

---

## 6. Telemetry simulator

| Property | Details |
|---|---|
| Services | auth, catalog, inventory, payment, order, notification |
| Dependencies | order calls auth, catalog, inventory, payment and notification; catalog calls inventory; payment calls auth |
| Normal behaviour | daily load cycle, autocorrelated drift, Gaussian noise, benign one-sample spikes, occasional global load bursts |
| Fault types | CPU spike, memory leak, DB connection exhaustion, high latency, HTTP 500 spike, service crash, dependency timeout |
| Fault shape | random intensity 0.4–1.0, ramps up over 1–4 samples |
| Propagation | direct callers affected 0–1 samples later; ×0.7 per hop; downstream services lose traffic in proportion to upstream failures |
| Confounders | 30% of scenarios contain an unrelated, concurrent local degradation on another service; unrelated deployments occur randomly |
| Traces | created with the OpenTelemetry SDK using a seeded ID generator, so runs are reproducible |

During development the first simulator version was too clean: failures always propagated one sample later, so the rule "the earliest anomalous service is the root" already scored 94% and XGBoost scored 100%. That perfect score was treated as a warning, not a success. Same-sample propagation, gradual onset and concurrent failures were added to make the benchmark realistic. Details: [docs/ml_methodology.md](docs/ml_methodology.md).

## 7. Anomaly detection

**Statistical (rolling z-score).** For each service and metric, a new value is compared with the mean and standard deviation of the last 20 *normal* values. If any metric is more than 3.5 standard deviations away, the sample is anomalous. Anomalous values are excluded from the baseline so a long incident does not become "the new normal", and the standard deviation has a floor so near-constant metrics do not produce huge scores.

**Isolation Forest.** Random trees isolate unusual points in fewer splits than normal ones. Metrics are first converted to per-service z-scores so one model fits all services. The threshold is the 99.5th percentile of scores on normal training data.

## 8. Incident correlation

Anomalies are processed in time order. An anomaly joins an open group when it occurred within 2 minutes of the group's latest anomaly **and** at least one of these holds:

- it is on a service already in the group,
- it is on a service directly connected to one in the group,
- it shares an error trace ID with the group, or
- it shares an error-log signature (numbers and IDs removed).

Groups with fewer than two anomalies are discarded as noise. The reason for every link is recorded.

## 9. Root-cause ranking

For each incident, TRACE builds one row per service with 13 features:

| Group | Features |
|---|---|
| Own symptoms | peak deviation of CPU, memory, latency, error rate and DB connections; request drop |
| Detector output | highest anomaly score, number of anomalous samples |
| Timing | seconds between the incident's first anomaly and this service's first anomaly |
| Graph position | number of failing services that depend on it; number of failing services it calls |
| Change and logs | deployed in the 15 minutes before the incident; count of ERROR/CRITICAL log lines |

An XGBoost classifier trained on labelled incidents scores each row, and sorting the scores gives the ranking.

- Scores are **ranking scores, not calibrated probabilities**, and the UI says so.
- The train/test split is **by scenario, never by row**, which prevents data leakage. A test checks that the splits are disjoint.
- XGBoost is compared against three baselines: random ranking, earliest anomaly, and highest anomaly score.
- Each prediction comes with XGBoost's native SHAP-style feature contributions, shown as green and red bars in the UI.

## 10. GenAI and RAG

```mermaid
flowchart LR
  A[load_context<br/>incident, services,<br/>ML ranking] --> B[retrieve<br/>vector + keyword search<br/>fused with RRF]
  B --> C[prepare_evidence<br/>E metrics, L logs, T traces,<br/>G deploys, P predictions,<br/>D runbooks, H history]
  C --> D[generate_report<br/>LLM JSON or labelled template]
  D --> E[validate<br/>refs exist, facts cited,<br/>candidate = model top-1,<br/>no overconfident wording]
```

| Stage | Implementation |
|---|---|
| Knowledge base | 9 hand-written runbooks and 5 fictional postmortems; resolved incidents are added automatically as history |
| Chunking | split at markdown headings, then 800-character windows with 150-character overlap (65 chunks) |
| Embeddings | `gemini-embedding-001` (1536 dimensions) on the free tier, any OpenAI-compatible model, or a labelled lexical mock |
| Vector storage | `vector(1536)` column in PostgreSQL with an HNSW index |
| Retrieval | pgvector cosine search and PostgreSQL full-text search, merged with Reciprocal Rank Fusion |
| Generation | strict JSON report: summary, what happened, leading candidate, evidence, history, runbooks, alternatives, next steps, uncertainties |
| Validation | removes invented references, relabels uncited "facts" as hypotheses, replaces a leading candidate that differs from the model's top-1, flags unknown services and overconfident wording |
| Follow-up chat | one conversation per incident; answers must cite evidence inline, invalid citations are marked |
| Resilience | automatic retries on rate limits (429) and overload (503); if the LLM still fails, the labelled template report is shown with the error |

Full explanation from the basics: [docs/genai_rag.md](docs/genai_rag.md).

## 11. Database design

15 tables in PostgreSQL with the `vector` extension:

| Group | Tables |
|---|---|
| Telemetry | `services`, `telemetry_records`, `logs`, `traces`, `deployments`, `simulation_runs` |
| Analysis | `anomalies`, `incidents`, `incident_services`, `root_cause_predictions` |
| Knowledge and AI | `runbooks`, `document_chunks` (HNSW vector index + GIN full-text index), `investigation_reports`, `conversations`, `messages` |

ER diagram and per-table explanations: [docs/database_schema.md](docs/database_schema.md).

---

## 12. Repository structure

```
TRACE/
├── backend/
│   ├── app/
│   │   ├── api/            REST routes and ORM-to-schema serializers
│   │   ├── core/           settings, logging, errors
│   │   ├── database/       engine/session, portable column types, init_db
│   │   ├── models/         SQLAlchemy models (15 tables)
│   │   ├── schemas/        Pydantic request/response models (the API contract)
│   │   ├── services/       telemetry, anomalies, incidents, RCA, jobs, simulation, dashboard
│   │   ├── telemetry/      topology, simulator, OpenTelemetry span generation
│   │   ├── ml/             anomaly_detection/, root_cause/, evaluation/, correlation, pipeline, artifacts/
│   │   ├── genai/          providers/, embeddings/, retrieval/, rag/, workflows/
│   │   ├── main.py         FastAPI application
│   │   └── worker.py       Redis job worker
│   ├── tests/              65 automated tests
│   ├── requirements.txt
│   └── Dockerfile
├── frontend/               React + TypeScript (components/, pages/, services/, hooks/, types/, styles/)
├── ml/                     generate_dataset.py, train_anomaly_model.py, train_root_cause_model.py, evaluate.py
├── data/
│   ├── runbooks/           knowledge base (authored runbooks and postmortems)
│   ├── processed/          scenarios, train/test split, dataset summary
│   ├── sample/             small readable CSV samples
│   └── raw/                full dataset (generated, not committed)
├── evaluation/             results/ (JSON, markdown, CSV) and charts/ (PNG)
├── scripts/                setup.sh, seed_database.py, run_demo.py, check_llm.py
├── docs/                   architecture, schema, ML, RAG, testing, guide/, thesis/, screenshots/
├── infrastructure/         docker-compose.yml
├── .github/workflows/      ci.yml
├── .env.example
└── README.md
```

## 13. Prerequisites

| Tool | Version | Check |
|---|---|---|
| Python | 3.12 or 3.13 | `python --version` |
| Node.js | 22 LTS | `node --version` |
| Git | any recent | `git --version` |
| Docker Desktop | recent (Compose v2.24+) | `docker compose version` |

Docker runs PostgreSQL and Redis; it must be **open and running** before you start them. A step-by-step guide for installing each tool is in [docs/guide/IMPLEMENTATION_GUIDE.md](docs/guide/IMPLEMENTATION_GUIDE.md).

## 14. Installation

```bash
git clone https://github.com/arpitraj18/TRACE.git
cd TRACE
```

**Windows (PowerShell)**

```powershell
python -m venv .venv
.venv\Scripts\Activate.ps1
pip install -r backend\requirements.txt
copy .env.example .env
cd frontend; npm install; cd ..
```

If PowerShell refuses to run the activation script, run `Set-ExecutionPolicy -Scope CurrentUser RemoteSigned` once.

**macOS / Linux**

```bash
./scripts/setup.sh
```

or manually:

```bash
python3 -m venv .venv
source .venv/bin/activate
pip install -r backend/requirements.txt
cp .env.example .env
cd frontend && npm install && cd ..
```

## 15. Configuration

All settings live in `.env` in the repository root. `.env.example` documents every variable. The file is listed in `.gitignore`, so API keys never reach GitHub.

| Variable | Default | Purpose |
|---|---|---|
| `DATABASE_URL` | `postgresql+psycopg://trace:trace@localhost:5432/trace` | Database connection |
| `JOB_BACKEND` | `inline` | `inline` runs jobs inside the API; `redis` uses Redis plus `python -m app.worker` |
| `DETECTION_METHOD` | `isolation_forest` | Which detector's anomalies become incidents |
| `LLM_PROVIDER` | `mock` | `mock`, `openai` (any OpenAI-compatible API, including Gemini) or `anthropic` |
| `LLM_MODEL` | | Model name for the chosen provider |
| `LLM_MAX_TOKENS` | `2500` | Token budget for reports and answers |
| `LLM_TEMPERATURE` | `0.2` | `-1` omits the parameter |
| `EMBEDDING_PROVIDER` | `mock` | `mock` or `openai` (any OpenAI-compatible embeddings API) |
| `EMBEDDING_DIM` | `1536` | Must match the vector column; rebuild the database after changing it |
| `CORS_ORIGINS` | local dev URLs | Frontend URLs allowed to call the API |

Without any API key, TRACE runs in **mock mode**: reports and answers are assembled by a template from the evidence and labelled "Mock", and embeddings use word hashing (lexical, labelled).

## 16. Connecting a free LLM (Gemini)

TRACE works with the Gemini API free tier through its OpenAI-compatible endpoint, for both chat and embeddings. No payment method is needed.

**1. Get a key.** Sign in at [aistudio.google.com](https://aistudio.google.com) → **Get API key** → **Create API key**. Do not enable billing.

**2. Configure `.env`.**

```
LLM_PROVIDER=openai
LLM_API_KEY=<your Gemini key>
LLM_BASE_URL=https://generativelanguage.googleapis.com/v1beta/openai/
LLM_MODEL=gemini-2.5-flash
LLM_MAX_TOKENS=8192
LLM_TEMPERATURE=-1
LLM_TIMEOUT_SECONDS=120

EMBEDDING_PROVIDER=openai
EMBEDDING_API_KEY=<the same Gemini key>
EMBEDDING_BASE_URL=https://generativelanguage.googleapis.com/v1beta/openai/
EMBEDDING_MODEL=gemini-embedding-001
EMBEDDING_DIM=1536
```

`LLM_PROVIDER=openai` is correct for Gemini: it selects the OpenAI-compatible request format. `LLM_MAX_TOKENS=8192` leaves room for the model's internal reasoning.

**3. Check which models respond.** Newer models are often overloaded on the free tier, and some older ones are retired for new users. Test candidates before choosing:

```bash
python scripts/check_llm.py gemini-2.5-flash gemini-3.5-flash-lite gemini-flash-lite-latest
```

```
OK    gemini-3.5-flash-lite          8.1s  -> 'TRACE OK'
OK    gemini-flash-lite-latest       1.5s  -> 'TRACE OK'
OK    gemini-2.5-flash               1.7s  -> 'TRACE OK'
```

Use a **fixed** model name (not a `-latest` alias) so results stay reproducible, and record which model you used.

**4. Rebuild the knowledge base** so every document is embedded with the real model (this replaces the demo data):

```bash
python scripts/seed_database.py --reset --yes --demo
```

**5. Restart the backend** (it reads `.env` only at start-up) and open **Settings** to confirm the provider and model.

Other providers work the same way: set `LLM_BASE_URL` to any OpenAI-compatible endpoint, or `LLM_PROVIDER=anthropic` with an Anthropic key.

## 17. Database setup

Start PostgreSQL (with pgvector) and Redis in Docker. Docker Desktop must be running.

```bash
docker compose -f infrastructure/docker-compose.yml up -d db redis
docker compose -f infrastructure/docker-compose.yml ps
```

Wait until both containers show `(healthy)`, then create the tables, load the knowledge base and generate about two hours of simulated history:

```bash
python scripts/seed_database.py --demo
```

The output ends with three correct root-cause rankings and `Done. Incidents in database: 3`.

| Seed option | Effect |
|---|---|
| `--demo` | Adds simulated history (skipped if telemetry already exists) |
| `--reset --yes` | Drops every TRACE table first |
| `--reset-knowledge` | Rebuilds only the knowledge base (needed after changing `EMBEDDING_DIM`) |
| `--force-reembed` | Re-embeds every document with the current provider |

## 18. Running TRACE

Open two terminals in the repository root, with the virtual environment active in the first.

**Terminal 1: backend**

```bash
cd backend
uvicorn app.main:app --reload --port 8000
```

Interactive API documentation: **http://localhost:8000/docs**

**Terminal 2: frontend**

```bash
cd frontend
npm run dev
```

Application: **http://localhost:5173**. The dev server forwards `/api` to the backend on port 8000.

With `JOB_BACKEND=redis`, also run `python -m app.worker` from `backend/` in a third terminal.

**Each time you come back:** start Docker Desktop, run `docker compose -f infrastructure/docker-compose.yml up -d db redis`, then start the two terminals again. Data persists between sessions.

## 19. Using TRACE

| Page | What you can do |
|---|---|
| Overview | System health, request/error/latency/CPU charts with incident windows shaded, service table, activity feed |
| Services | Each service like a repository, with tabs for overview, metrics, logs, traces and incidents |
| Incidents | Issue-style list with open/resolved filters, severity, service, search and sorting |
| Incident detail | Observed facts, metric chart, root-cause ranking with feature contributions, logs, failing traces, deployments, timeline, ground truth, AI report and chat |
| Root Cause Analysis | Rankings and feature values for every incident; global feature importance |
| AI Investigations | Reports with clickable evidence, retrieved runbooks and similar incidents, follow-up questions |
| Model Evaluation | Results produced by `ml/evaluate.py` (nothing is hard-coded) |
| Fault Simulator | Inject a fault and watch the pipeline run like a CI job |
| Documentation | Browse the knowledge base and test hybrid retrieval |
| Settings | Database, job backend, loaded models, LLM and embedding status |

**Simulating a fault from the command line**

```bash
curl -X POST localhost:8000/api/incidents/simulate -H "Content-Type: application/json" \
  -d '{"fault_type":"db_connection_exhaustion","service":"payment-service","duration_minutes":5,"intensity":0.85}'
python scripts/run_demo.py      # runs the whole flow end to end and prints each step
```

Fault types: `cpu_spike`, `memory_spike`, `db_connection_exhaustion`, `high_latency`, `http_500_spike`, `service_crash`, `dependency_timeout`, or `none` for normal traffic.

## 20. Dataset, training and evaluation

Trained model artifacts are committed in `backend/app/ml/artifacts/`, so the application works immediately. To reproduce every result:

```bash
python ml/generate_dataset.py        # 372 scenarios, about 40 s, deterministic (seed 2026)
python ml/train_anomaly_model.py     # Isolation Forest on normal training data only
python ml/train_root_cause_model.py  # XGBoost on incidents from training scenarios
python ml/evaluate.py                # about 1 min; writes evaluation/results and evaluation/charts
```

| Dataset item | Value |
|---|---|
| Scenarios | 372 (336 with an injected fault, 36 normal) |
| Split | 200 train, 88 test, 84 stress test (evaluation only), by scenario |
| Metric rows / log lines / spans | 200,880 / 211,835 / 334,800 |
| Ground-truth anomalous rows | 7.57% |

The full data dictionary is in [docs/ml_methodology.md](docs/ml_methodology.md#3-data-dictionary). The raw files are not committed (19 MB) because the generator recreates them exactly.

## 21. Running tests

```bash
cd backend
pytest
```

Expected: `64 passed, 1 skipped` (the skipped test needs a Redis test URL). Tests use an in-memory database and mocked LLM calls, so they need no services and cost nothing.

To run the same suite against PostgreSQL + pgvector and Redis:

```bash
docker compose -f infrastructure/docker-compose.yml exec db createdb -U trace trace_test
TEST_DATABASE_URL=postgresql+psycopg://trace:trace@localhost:5432/trace_test \
TEST_REDIS_URL=redis://localhost:6379/1 pytest          # 65 passed
```

What each test file covers: [docs/testing.md](docs/testing.md). GitHub Actions runs both configurations, an ML pipeline smoke test and the frontend build on every push.

---

## 22. Deployment

TRACE runs on free hosting services.

| | |
|---|---|
| Live application | https://trace-ui.onrender.com |
| API documentation | https://trace-api-w71b.onrender.com/docs |
| Deployed version | `f85ecfd` |
| Deployed on | 2026-11-29 |

The free services sleep when idle. The first visit after a pause can take about 30–60 seconds while the backend wakes up.

### Free hosting architecture

| Part | Service | Plan |
|---|---|---|
| Backend (FastAPI + ML models) | Render web service, built from `backend/Dockerfile` | Free |
| Frontend (static React build) | Render static site | Free |
| Database (PostgreSQL + pgvector 0.8.7) | Neon | Free |
| LLM and embeddings | Gemini API (`gemini-2.5-flash`, `gemini-embedding-001`) | Free tier |
| Background jobs | inline (`JOB_BACKEND=inline`), no Redis needed | n/a |

```mermaid
flowchart LR
  U[Browser] --> FE[Render static site<br/>React build]
  U -->|/api, CORS| BE[Render web service<br/>FastAPI + ML models]
  BE --> DB[(Neon<br/>PostgreSQL + pgvector)]
  BE --> G[[Gemini API<br/>chat + embeddings]]
```

Measured memory use of the backend through a realistic workload (start-up, three simulations, an investigation report and dashboard queries) peaked at **256 MB**, within the 512 MB free instance.

### How it was deployed

**1. Database (Neon)**

- Created a free project and copied its connection string.
- Changed the prefix from `postgresql://` to `postgresql+psycopg://` (selects the psycopg 3 driver).
- Seeded it from a laptop by pointing `DATABASE_URL` at Neon for one command, so connection problems show up immediately:

  ```powershell
  $env:DATABASE_URL="postgresql+psycopg://<user>:<password>@<host>/<database>?sslmode=require&channel_binding=require"
  python scripts/seed_database.py --demo
  Remove-Item Env:DATABASE_URL
  ```

**2. Backend (Render web service)**

| Setting | Value |
|---|---|
| Runtime | Docker |
| Root directory | (empty) |
| Dockerfile path | `backend/Dockerfile` |
| Docker build context | `.` |
| Instance type | Free |
| Health check path | `/api/health` |
| Start command | default (from the Dockerfile) |

Environment variables (secrets are stored in Render, never in the repository):

```
DATABASE_URL=postgresql+psycopg://<neon connection string>
JOB_BACKEND=inline
ENVIRONMENT=demo
LOG_LEVEL=INFO
CORS_ORIGINS=https://trace-ui.onrender.com,http://localhost:5173
LLM_PROVIDER=openai
LLM_API_KEY=<Gemini key>
LLM_BASE_URL=https://generativelanguage.googleapis.com/v1beta/openai/
LLM_MODEL=gemini-2.5-flash
LLM_MAX_TOKENS=8192
LLM_TEMPERATURE=-1
LLM_TIMEOUT_SECONDS=120
EMBEDDING_PROVIDER=openai
EMBEDDING_API_KEY=<Gemini key>
EMBEDDING_BASE_URL=https://generativelanguage.googleapis.com/v1beta/openai/
EMBEDDING_MODEL=gemini-embedding-001
EMBEDDING_DIM=1536
```

The embedding settings must match those used when seeding the database; otherwise stored vectors and query vectors come from different models and search results become meaningless.

**3. Frontend (Render static site)**

| Setting | Value |
|---|---|
| Root directory | `frontend` |
| Build command | `npm ci && npm run build` |
| Publish directory | `dist` |
| Environment | `VITE_API_BASE=https://trace-api-w71b.onrender.com`, `NODE_VERSION=22` |
| Rewrite rule | `/*` → `/index.html` (action: Rewrite) |

`VITE_API_BASE` is read only at build time, so changing it requires a rebuild. The rewrite rule lets pages such as `/incidents/3` load directly and survive a refresh.

**4. Verification**

On the live site: overview and incidents load, Settings shows `gemini-2.5-flash` in LLM mode, a fault simulation creates an incident with a correct ranking, an investigation report and a cited follow-up answer are generated, and refreshing an incident page works.

### Problems met during deployment

| Problem | Cause | Fix |
|---|---|---|
| Static site: "Publish directory dist does not exist" | Build command field was empty | Set `npm ci && npm run build` |
| Browser: "blocked by CORS policy" | Backend did not list the frontend origin | `CORS_ORIGINS=https://trace-ui.onrender.com` (no trailing slash), then wait for the redeploy |
| "Not Found" when refreshing a page | No rewrite rule for client-side routes | Rewrite `/*` → `/index.html` |
| Render: "New primary port detected: 8000" | Render detected the app's port and adjusted automatically | None needed; optionally set `PORT=8000` |

### Things to know about the free deployment

- There is no login. Anyone with the link can run simulations and generate reports using the free Gemini quota, so share the link only with people who need it.
- Free-tier LLM models can be busy; TRACE retries and, if needed, shows the labelled template report.
- The deployed copy is a demo; the local setup remains the main development environment.

A paid, production-style alternative on AWS (ECS Fargate, RDS with pgvector, ElastiCache, S3 + CloudFront) is described in [docs/aws_deployment.md](docs/aws_deployment.md).

## 23. Running everything with Docker

```bash
docker compose -f infrastructure/docker-compose.yml up --build
```

| Service | URL |
|---|---|
| UI (nginx) | http://localhost:8080 |
| API | http://localhost:8000/docs |

The API container creates the tables and demo history on first start; the worker processes simulation jobs through Redis. API keys are read from `.env`.

## 24. API reference

Interactive documentation for every endpoint is generated at `/docs`. Main groups:

| Group | Endpoints |
|---|---|
| Telemetry | `POST /api/telemetry/ingest`, `GET /api/telemetry`, `GET /api/telemetry/services`, `GET /api/telemetry/services/{name}`, `GET /api/telemetry/logs`, `GET /api/telemetry/traces` |
| Anomalies | `POST /api/anomalies/detect`, `GET /api/anomalies`, `GET /api/anomalies/{id}` |
| Incidents | `GET /api/incidents`, `GET /api/incidents/{id}`, `PATCH /api/incidents/{id}`, `POST /api/incidents/simulate` |
| Root cause | `POST /api/incidents/{id}/analyze`, `GET /api/incidents/{id}/root-cause` |
| GenAI | `POST /api/incidents/{id}/investigate`, `GET /api/incidents/{id}/investigation`, `POST /api/incidents/{id}/chat`, `GET /api/incidents/{id}/chat` |
| Dashboard | `GET /api/dashboard/summary`, `/metrics`, `/service-health`, `/activity` |
| Knowledge base | `GET /api/runbooks`, `GET /api/runbooks/{slug}`, `POST /api/runbooks/reindex`, `POST /api/runbooks/search` |
| Jobs and system | `GET /api/jobs`, `GET /api/jobs/{id}`, `GET /api/simulations`, `GET /api/simulations/fault-types`, `GET /api/evaluation`, `GET /api/health`, `GET /api/system/status` |

---

## 25. Results

Measured on the held-out test split of the synthetic dataset (seed 2026). Run on 2026-11-29 with `python ml/evaluate.py`; full tables in [evaluation/results/results.md](evaluation/results/results.md).

### Root-cause ranking

77 test incidents, 6 candidate services each.

| Method | Top-1 | Top-3 | MRR | Stress test Top-1 |
|---|---|---|---|---|
| Random (expected) | 0.167 | 0.500 | 0.408 | 0.167 |
| Earliest anomaly | 0.701 | 0.987 | 0.842 | 0.452 |
| Highest anomaly score | 0.844 | 1.000 | 0.918 | 0.583 |
| **XGBoost** | **0.948** | **1.000** | **0.974** | **0.821** |

| Further result | Value |
|---|---|
| 5-fold cross-validation, grouped by scenario | XGBoost Top-1 0.964 ± 0.059 |
| Incidents with a concurrent distractor (21 of 77) | XGBoost 0.809, highest score 0.667, earliest anomaly 0.286 |
| Hardest unseen fault type (leave-one-type-out) | memory leak, Top-1 0.778 |
| XGBoost as a service-level classifier at 0.5 | precision 0.884, recall 0.987, F1 0.932 |

![Root-cause comparison](evaluation/charts/e3_rca_comparison.png)

### Anomaly detection and correlation

| Method | Precision | Recall | F1 | False incidents per hour (normal data) |
|---|---|---|---|---|
| Statistical z-score | 0.662 | 0.736 | 0.697 | 4.36 |
| Isolation Forest | 0.875 | 0.475 | 0.616 | 0.49 |

The statistical detector finds more affected samples, but Isolation Forest produces about 9× fewer false incidents and purer incidents (0.91 vs 0.71), so TRACE correlates Isolation Forest anomalies.

### Retrieval with real embeddings

With `gemini-embedding-001`, the query *"no free database connections available"* retrieved the *Database connection pool exhaustion* runbook at **rank 1**, although the two share almost no words. This is a single observation, not a systematic retrieval benchmark.

### Reproducibility

The main results (E1–E3, E6) are identical across Linux and Windows because they use the committed model. Results that retrain models during evaluation vary slightly between platforms (cross-validation Top-1: 0.972 ± 0.042 on Linux, 0.964 ± 0.059 on Windows) because XGBoost's floating-point arithmetic differs marginally between systems.

## 26. Screenshots

| | |
|---|---|
| ![Overview](docs/screenshots/overview.png) | ![Incidents](docs/screenshots/incidents.png) |
| **Overview**: health, activity charts, service table, feed | **Incidents**: issue-style list with filters |
| ![AI investigation](docs/screenshots/ai-investigation.png) | ![Model evaluation](docs/screenshots/model-evaluation.png) |
| **AI investigation**: categorised, cited report | **Model evaluation**: results read from the evaluation run |
| ![Fault simulator](docs/screenshots/fault-simulator.png) | ![Root cause](docs/screenshots/root-cause.png) |
| **Fault simulator**: CI-style pipeline log | **Root cause analysis**: rankings and feature contributions |

All twelve pages plus mobile views are in [docs/screenshots/](docs/screenshots/).

## 27. Verification status

| Item | Status |
|---|---|
| Dataset generation, training and evaluation | Verified on Linux and Windows; results above from the Windows run |
| Automated tests on SQLite | 64 passed, 1 skipped (Linux and Windows, Python 3.12 and 3.13) |
| Automated tests on PostgreSQL + pgvector + Redis | 65 passed (Linux) |
| Full local flow (simulation, incident, ranking, report, chat) | Verified on Windows with PostgreSQL and Redis in Docker |
| Real LLM and embeddings | Verified with the Gemini API free tier (`gemini-2.5-flash`, `gemini-embedding-001`) |
| Frontend | Type-check and production build pass; 12 pages checked at desktop and mobile sizes |
| GitHub Actions | Passing (backend tests on SQLite and PostgreSQL, ML smoke test, frontend build) |
| Full Docker Compose stack (`up --build`) | Not run; the backend image is built and run by Render, and PostgreSQL/Redis run locally in Docker |
| Free cloud deployment | Live at https://trace-ui.onrender.com (Render + Neon + Gemini), all checks passing |

## 28. Limitations and future work

**Limitations**

- **Synthetic data.** Failures propagate only along the declared dependency graph, so accuracy on real systems is expected to be lower. The stress test shows the drop when an unrelated service fails at the same time (0.948 to 0.821 Top-1).
- **Fixed topology.** Six services defined in code; ingested telemetry must use these names.
- **Uncalibrated scores.** Ranking scores are not probabilities.
- **Free-tier LLMs.** Models can be overloaded or retired; TRACE retries and falls back to the labelled template, but report quality depends on the model available.
- **No authentication or schema migrations.** Intended for local or demo use.

**Future work**

Evaluation on public datasets (LogHub, AIOps Challenge), learning the dependency graph from traces, graph-based or causal root-cause methods, probability calibration, human evaluation of report quality and hallucination rates, a systematic retrieval benchmark (mock vs real embeddings), streaming ingestion through an OpenTelemetry Collector, Alembic migrations and authentication.

## 29. Documentation

| Document | Contents |
|---|---|
| [docs/guide/IMPLEMENTATION_GUIDE.md](docs/guide/IMPLEMENTATION_GUIDE.md) | 16-phase beginner guide: what, why, commands, expected output, common errors |
| [docs/architecture.md](docs/architecture.md) | Components, request flows, design decisions |
| [docs/database_schema.md](docs/database_schema.md) | ER diagram and every table |
| [docs/ml_methodology.md](docs/ml_methodology.md) | Dataset, data dictionary, models, evaluation, ML concepts explained |
| [docs/genai_rag.md](docs/genai_rag.md) | Embeddings, retrieval, LangGraph workflow, grounding |
| [docs/testing.md](docs/testing.md) | What every test verifies |
| [docs/demo_and_viva.md](docs/demo_and_viva.md) | Six-minute demo script, viva questions, resume bullets |
| [docs/aws_deployment.md](docs/aws_deployment.md) | Optional AWS deployment |
| [docs/thesis/](docs/thesis/) | Thesis chapter drafts, references and appendices |

## 30. Troubleshooting

| Problem | Solution |
|---|---|
| `failed to connect to the docker API` | Open Docker Desktop and wait for "Engine running" |
| `connection refused` on port 5432 | Docker containers are not running, or another PostgreSQL uses port 5432 |
| `ModuleNotFoundError: No module named 'app'` | Run backend commands from inside the `backend` folder with the virtual environment active |
| UI shows "Cannot reach the TRACE API" | The backend (Terminal 1) is not running |
| Report labelled "Mock" after adding a key | Restart the backend; `.env` is read only at start-up |
| Report shows "The LLM call failed (503)" | The model is overloaded; wait, or pick another model with `scripts/check_llm.py` |
| LLM error 404 "no longer available" | That model is retired for new users; choose one from the list `check_llm.py` confirms |
| Request timed out | The model is busy; raise `LLM_TIMEOUT_SECONDS` or switch to a lighter model |
| `Embedding API returned ...` during seeding | Check `EMBEDDING_API_KEY`, `EMBEDDING_BASE_URL` and `EMBEDDING_MODEL` |
| Git warns "LF will be replaced by CRLF" | Harmless line-ending conversion on Windows |
| Live site: "Cannot reach the TRACE API" | Backend asleep (wait 30–60 s), or `CORS_ORIGINS` on the backend does not match the frontend URL exactly |
| Live site: "Not Found" after refreshing a page | Add the rewrite rule `/*` → `/index.html` (Rewrite) on the static site |

## 31. License and author

Released under the MIT License (see [LICENSE](LICENSE)).

Built by **Arpit Raj** as a final-year B.Tech Computer Science and Engineering project at **BIT Mesra**, 2027.

arpitimp18@gmail.com
https://www.linkedin.com/in/arpitrajj/