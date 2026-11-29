# TRACE

**Intelligent incident detection and root cause analysis for multi-service applications.**

TRACE watches the telemetry of six services, detects unusual behaviour with machine learning, groups related anomalies into incidents, ranks the most likely root-cause service with XGBoost, and then uses retrieval-augmented generation (RAG) to write an evidence-grounded investigation report that an engineer can question further.

![Incident detail page](docs/screenshots/incident-detail.png)

> All telemetry in TRACE comes from a built-in simulator with controlled fault injection. Every result below is measured on that synthetic data, not on a production system.

---

## Contents

1. [Problem statement](#1-problem-statement) · 2. [Motivation](#2-motivation) · 3. [Key features](#3-key-features) · 4. [Architecture](#4-architecture) · 5. [Technology stack](#5-technology-stack) · 6. [System workflow](#6-system-workflow) · 7. [Anomaly detection](#7-anomaly-detection) · 8. [Incident correlation](#8-incident-correlation) · 9. [Root-cause ML](#9-root-cause-machine-learning) · 10. [GenAI and RAG](#10-genai-and-rag-workflow) · 11. [Database](#11-database-design) · 12. [Repository structure](#12-repository-structure) · 13. [Prerequisites](#13-prerequisites) · 14. [Installation](#14-installation-from-scratch) · 15. [Environment variables](#15-environment-variables) · 16. [API keys](#16-api-key-configuration-optional) · 17. [Database setup](#17-database-setup) · 18. [Dataset generation](#18-dataset-generation) · 19. [Model training](#19-model-training) · 20. [Backend](#20-running-the-backend) · 21. [Frontend](#21-running-the-frontend) · 22. [Docker](#22-running-everything-with-docker) · 23. [Fault simulation](#23-fault-simulation) · 24. [Investigating an incident](#24-investigating-an-incident) · 25. [AI reports](#25-ai-report-generation) · 26. [Tests](#26-running-tests) · 27. [Model evaluation](#27-model-evaluation) · 28. [Results](#28-results) · 29. [Screenshots](#29-screenshots) · 30. [Verification status](#30-verification-status) · 31. [Limitations](#31-known-limitations) · 32. [Future work](#32-future-improvements) · 33. [Thesis](#33-thesis-documentation)

---

## 1. Problem statement

Modern applications are built from many services that call one another. When one fails, the failure spreads: a payment service whose database connection pool is exhausted becomes slow, the order service that calls it starts timing out, and services further along receive fewer requests. Monitoring tools show thousands of metrics, logs and traces, but answering *what happened, where it started, what else was affected, and what to check next* still takes an engineer a lot of manual work.

## 2. Motivation

The loudest service is often not the guilty one. In the example above, order-service shows the most errors, yet payment-service is the origin. TRACE tests whether a small, explainable pipeline can (a) turn raw telemetry into a few meaningful incidents, (b) rank the true origin first more often than simple rules of thumb, and (c) explain its findings in plain language **without letting a language model invent the answer**.

## 3. Key features

| Area | What TRACE does |
|---|---|
| Telemetry | Simulates 6 services with metrics, logs, OpenTelemetry traces and deployments; 7 fault types with ground truth |
| Detection | Rolling z-score detector and an Isolation Forest, compared experimentally |
| Correlation | Groups anomalies by time, dependencies, shared traces and similar error logs; every link is explainable |
| Root cause | XGBoost ranks every service per incident with 13 engineered features and per-prediction feature contributions |
| GenAI | 5-step LangGraph workflow: context → hybrid retrieval (pgvector + full-text) → evidence → report → grounding validation |
| Grounding | Every statement is labelled *observed*, *ML prediction*, *hypothesis* or *action* and cites evidence IDs that are checked automatically |
| Mock mode | Runs fully without API keys; template output is clearly labelled and never presented as an LLM |
| UI | GitHub-dark-inspired React app: overview, services, issue-style incidents, investigations, model insights, CI-style fault simulator |
| Engineering | FastAPI, PostgreSQL + pgvector, Redis job queue, 65 automated tests, Docker Compose, GitHub Actions |

## 4. Architecture

TRACE is a **modular monolith**: one FastAPI application with clear internal modules, plus one small worker process for background jobs.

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
    W[Redis worker<br/>simulation jobs]
    DB[(PostgreSQL<br/>+ pgvector)]
    R[(Redis)]
    LLM[[Hosted LLM / embeddings<br/>or labelled mock]]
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

More detail: [docs/architecture.md](docs/architecture.md).

## 5. Technology stack

| Layer | Technology |
|---|---|
| Backend | Python 3.12, FastAPI, Pydantic, SQLAlchemy 2, Uvicorn |
| ML | scikit-learn (Isolation Forest), XGBoost, pandas, NumPy, joblib, matplotlib |
| GenAI | LangGraph, hosted LLM (Anthropic or any OpenAI-compatible API), hosted embeddings, pgvector, PostgreSQL full-text search |
| Data | PostgreSQL 16 + pgvector, Redis 7 |
| Telemetry | OpenTelemetry SDK (spans), Python logging |
| Frontend | React 18, TypeScript, Vite, Recharts, Lucide icons |
| Infrastructure | Docker, Docker Compose, GitHub Actions |

## 6. System workflow

1. **Generate**: the simulator produces 30-second samples for each service; a fault (e.g. DB pool exhaustion in payment-service) is injected and propagates to callers.
2. **Store**: metrics, logs, spans and deployments go to PostgreSQL.
3. **Detect**: both detectors score every sample; flagged samples become anomaly records.
4. **Correlate**: related anomalies become one incident with a severity and title.
5. **Rank**: XGBoost scores every service; the top score is the *leading candidate*.
6. **Investigate** (on demand): LangGraph retrieves runbooks and past incidents, builds numbered evidence, asks the LLM (or the mock template) for a structured report, and validates it.
7. **Ask**: engineers ask follow-up questions; answers cite evidence IDs.

## 7. Anomaly detection

- **Statistical (rolling z-score).** For each service and metric, compare the new value with the mean and standard deviation of the last 20 *normal* values. If any metric is more than 3.5 standard deviations away, the sample is anomalous. Anomalous values are kept out of the baseline so a long incident does not become "the new normal".
- **Isolation Forest.** Random trees isolate unusual points in few splits. Metrics are first converted to per-service z-scores so one model fits all services. The threshold is the 99.5th percentile of scores on normal training data.

Details and maths: [docs/ml_methodology.md](docs/ml_methodology.md).

## 8. Incident correlation

Anomalies are processed in time order. An anomaly joins an open group if it occurred within 2 minutes of the group's latest anomaly **and** it is on the same service, on a directly connected service, shares an error trace ID, or shares an error-log signature. Groups with fewer than 2 anomalies are discarded as noise. The reason for every link is recorded.

## 9. Root-cause machine learning

For each incident TRACE builds one row per service with 13 features: peak deviations of CPU, memory, latency, error rate and DB connections, request drop, anomaly score and count, time since the incident's first anomaly, number of failing dependents, number of failing dependencies, recent deployment, and error-log count. An XGBoost classifier trained on labelled incidents scores each row; sorting the scores gives the ranking.

- Scores are **ranking scores, not calibrated probabilities**, and the UI says so.
- The train/test split is **by scenario**, never by row, to prevent leakage (a test incident must be completely unseen).
- XGBoost is compared with three baselines: random ranking, earliest anomaly, and highest anomaly score.

## 10. GenAI and RAG workflow

```mermaid
flowchart LR
  A[load_context<br/>incident, services,<br/>ML ranking] --> B[retrieve<br/>vector + keyword search<br/>fused with RRF]
  B --> C[prepare_evidence<br/>E# metrics, L# logs, T# traces,<br/>G# deploys, P# predictions,<br/>D# runbooks, H# history]
  C --> D[generate_report<br/>LLM JSON or labelled template]
  D --> E[validate<br/>refs exist, facts cited,<br/>candidate = model top-1,<br/>no overconfident language]
```

The LLM never decides the root cause. It receives the ML ranking as evidence `P#`, must cite IDs for every statement, and the validator **replaces** any leading candidate that differs from the model's top-1, removes invented references, and relabels uncited "facts" as hypotheses. Full explanation: [docs/genai_rag.md](docs/genai_rag.md).

## 11. Database design

15 tables: `services`, `telemetry_records`, `logs`, `traces`, `deployments`, `simulation_runs`, `anomalies`, `incidents`, `incident_services`, `root_cause_predictions`, `runbooks`, `document_chunks` (pgvector `vector(1536)` with an HNSW index and a GIN full-text index), `investigation_reports`, `conversations`, `messages`. ER diagram and per-table explanation: [docs/database_schema.md](docs/database_schema.md).

## 12. Repository structure

```
TRACE/
├── backend/
│   ├── app/
│   │   ├── api/            REST routes and ORM→schema serializers
│   │   ├── core/           settings, logging, errors
│   │   ├── database/       engine/session, portable column types, init_db
│   │   ├── models/         SQLAlchemy models (15 tables)
│   │   ├── schemas/        Pydantic request/response models (the API contract)
│   │   ├── services/       business logic: telemetry, anomalies, incidents, RCA, jobs, dashboard
│   │   ├── telemetry/      topology, simulator, OpenTelemetry span generation
│   │   ├── ml/             anomaly_detection/, root_cause/, evaluation/, correlation, pipeline, artifacts/
│   │   ├── genai/          providers/, embeddings/, retrieval/, rag/, workflows/
│   │   ├── main.py         FastAPI app
│   │   └── worker.py       Redis job worker
│   ├── tests/              59 test functions (65 test cases)
│   ├── requirements.txt
│   └── Dockerfile
├── frontend/               React + TypeScript (components/, pages/, services/, hooks/, types/, styles/)
├── ml/                     generate_dataset.py, train_anomaly_model.py, train_root_cause_model.py, evaluate.py
├── data/                   runbooks/ (authored), processed/ (scenarios, split), sample/ (small CSVs), raw/ (generated)
├── evaluation/             results/ (JSON, markdown, CSV) and charts/ (PNG)
├── scripts/                setup.sh, seed_database.py, run_demo.py
├── docs/                   architecture, schema, ML, RAG, guide/, thesis/, screenshots/, demo and viva material
├── infrastructure/         docker-compose.yml
├── .github/workflows/      ci.yml
├── .env.example  .gitignore  LICENSE  README.md
```

## 13. Prerequisites

| Tool | Version used | Check with |
|---|---|---|
| Python | 3.12 | `python3 --version` |
| Node.js | 22 (18+ should work) | `node --version` |
| Git | any recent | `git --version` |
| Docker Desktop | recent (Compose v2.24+) | `docker compose version` |

Docker is only needed to run PostgreSQL and Redis easily (or the whole stack). Beginners: [docs/guide/IMPLEMENTATION_GUIDE.md](docs/guide/IMPLEMENTATION_GUIDE.md) explains installing each tool.

## 14. Installation from scratch

```bash
git clone <your-repo-url> TRACE
cd TRACE
./scripts/setup.sh          # venv, Python packages, .env, npm packages (macOS/Linux/WSL)
```

Manual equivalent (also for Windows PowerShell, replacing `source .venv/bin/activate` with `.venv\Scripts\Activate.ps1`):

```bash
python3 -m venv .venv
source .venv/bin/activate
pip install -r backend/requirements.txt
cp .env.example .env
cd frontend && npm install && cd ..
```

## 15. Environment variables

All settings live in `.env` (see `.env.example`, every line is commented). The defaults run locally without any API key:

```
DATABASE_URL=postgresql+psycopg://trace:trace@localhost:5432/trace
JOB_BACKEND=inline          # or redis (then also run: python -m app.worker)
LLM_PROVIDER=mock           # mock | anthropic | openai
EMBEDDING_PROVIDER=mock     # mock | openai
```

## 16. API key configuration (optional)

Without keys TRACE runs in **mock mode**: reports and chat answers are assembled by a template and labelled "Mock"; embeddings use word hashing (lexical, labelled). To use real models:

```
# Anthropic Claude
LLM_PROVIDER=anthropic
LLM_API_KEY=<your key>
LLM_MODEL=<a model id your key can access>

# or any OpenAI-compatible chat API
LLM_PROVIDER=openai
LLM_API_KEY=<your key>
LLM_BASE_URL=https://api.openai.com/v1
LLM_MODEL=<model id>

# Embeddings (OpenAI-compatible /embeddings endpoint)
EMBEDDING_PROVIDER=openai
EMBEDDING_API_KEY=<your key>
EMBEDDING_MODEL=text-embedding-3-small
EMBEDDING_DIM=1536
```

After changing the embedding provider, rebuild the vectors: `python scripts/seed_database.py --force-reembed` (or `--reset-knowledge` if `EMBEDDING_DIM` changed). Keys are read only from the environment and are never stored in the database or sent to the browser.

## 17. Database setup

```bash
# Start PostgreSQL (with pgvector) and Redis in Docker
docker compose -f infrastructure/docker-compose.yml up -d db redis

# Create tables, enable pgvector, load runbooks, and create ~2 hours of simulated demo history
source .venv/bin/activate
python scripts/seed_database.py --demo
```

Expected output ends with three correct root-cause rankings and `Done. Incidents in database: 3`. Re-running is safe (`--reset --yes` starts from scratch).

## 18. Dataset generation

```bash
python ml/generate_dataset.py     # ~25 s; deterministic with --seed 2026 (default)
```

Produces 372 scenarios (336 with an injected fault, 36 normal): 200,880 metric rows, 211,835 log lines, 334,800 spans. Files: `data/raw/*.csv.gz`, `data/processed/{scenarios,split,dataset_summary}.json`, and small readable samples in `data/sample/`. The data dictionary is in [docs/ml_methodology.md](docs/ml_methodology.md#3-data-dictionary).

## 19. Model training

Trained artifacts are already committed in `backend/app/ml/artifacts/`, so the app works immediately. To retrain:

```bash
python ml/train_anomaly_model.py        # Isolation Forest on normal training data only
python ml/train_root_cause_model.py     # XGBoost on incidents from training scenarios
```

## 20. Running the backend

```bash
cd backend
uvicorn app.main:app --reload --port 8000
```

Open http://localhost:8000/docs for interactive Swagger documentation of every endpoint. With `JOB_BACKEND=redis`, also run `python -m app.worker` in a second terminal.

## 21. Running the frontend

```bash
cd frontend
npm run dev          # http://localhost:5173  (proxies /api to http://localhost:8000)
```

## 22. Running everything with Docker

```bash
docker compose -f infrastructure/docker-compose.yml up --build
```

UI at http://localhost:8080, API at http://localhost:8000/docs. The API container seeds the database and demo history on first start. See [Verification status](#30-verification-status): the Compose file was syntax-checked but not built in the environment where TRACE was developed.

## 23. Fault simulation

UI: **Fault Simulator** → choose a fault type, target service, duration and intensity → **Run simulation**. The job's steps and log stream like a CI run, and the result says whether the model's top-1 matched the injected fault.

API / command line:

```bash
curl -X POST localhost:8000/api/incidents/simulate -H 'Content-Type: application/json' \
  -d '{"fault_type":"db_connection_exhaustion","service":"payment-service","duration_minutes":5,"intensity":0.85}'
curl localhost:8000/api/jobs/<job id>        # poll progress
python scripts/run_demo.py                   # does the whole flow end-to-end and prints each step
```

Fault types: `cpu_spike`, `memory_spike`, `db_connection_exhaustion`, `high_latency`, `http_500_spike`, `service_crash`, `dependency_timeout`, or `none` for normal traffic.

## 24. Investigating an incident

Open **Incidents** → select one. The page shows the observed facts (affected services, metric chart, logs, failing traces, deployments, dependencies), the root-cause ranking with feature contributions, a two-part timeline (telemetry vs analysis), and simulation ground truth for evaluation.

## 25. AI report generation

Click **Generate investigation report** (or `POST /api/incidents/{id}/investigate`). The report contains: summary, what happened, leading candidate and why it was ranked first, supporting telemetry and logs, related historical incidents, runbook references, alternative explanations, recommended steps, uncertainties, grounding checks and the evidence list. Ask follow-ups below it (`POST /api/incidents/{id}/chat`).

## 26. Running tests

```bash
cd backend
pytest                                   # 64 pass + 1 skipped (Redis) on SQLite; no services or API keys needed

# Against real PostgreSQL + pgvector and Redis:
TEST_DATABASE_URL=postgresql+psycopg://trace:trace@localhost:5432/trace_test \
TEST_REDIS_URL=redis://localhost:6379/1 pytest      # 65 pass
```

(Create the test database first: `docker compose -f infrastructure/docker-compose.yml exec db createdb -U trace trace_test`.) External LLM calls are mocked at the HTTP layer, so tests cost nothing. What each test file covers: [docs/testing.md](docs/testing.md).

## 27. Model evaluation

```bash
python ml/evaluate.py      # ~35 s; writes evaluation/results/ and evaluation/charts/
```

The **Model Evaluation** page reads `evaluation/results/evaluation_results.json`; nothing is hard-coded.

## 28. Results

Measured on the held-out test split of the synthetic dataset (seed 2026). Full tables: [evaluation/results/results.md](evaluation/results/results.md).

**Root-cause ranking** (77 test incidents, 6 candidate services each)

| Method | Top-1 | Top-3 | MRR | Stress-test Top-1 (84 incidents) |
|---|---|---|---|---|
| Random (expected) | 0.167 | 0.500 | 0.408 | 0.167 |
| Earliest anomaly | 0.701 | 0.987 | 0.842 | 0.452 |
| Highest anomaly score | 0.844 | 1.000 | 0.918 | 0.583 |
| **XGBoost** | **0.948** | **1.000** | **0.974** | **0.821** |

5-fold cross-validation grouped by scenario: XGBoost Top-1 0.972 ± 0.042. Weakest unseen fault type (leave-one-type-out): memory leaks, Top-1 0.778.

**Anomaly detection** (row level)

| Method | Precision | Recall | F1 | False incidents per hour on normal data |
|---|---|---|---|---|
| Statistical z-score | 0.662 | 0.736 | 0.697 | 4.36 |
| Isolation Forest | 0.875 | 0.475 | 0.616 | 0.49 |

The statistical detector has the higher F1, but Isolation Forest produces about 9× fewer false incidents, so TRACE correlates Isolation Forest anomalies. Interpretation and caveats: [docs/ml_methodology.md](docs/ml_methodology.md#8-results-and-interpretation).

![Root-cause comparison](evaluation/charts/e3_rca_comparison.png)

## 29. Screenshots

| | |
|---|---|
| ![Overview](docs/screenshots/overview.png) Overview | ![Incidents](docs/screenshots/incidents.png) Incidents |
| ![AI investigation](docs/screenshots/ai-investigation.png) AI investigation | ![Model evaluation](docs/screenshots/model-evaluation.png) Model evaluation |
| ![Fault simulator](docs/screenshots/fault-simulator.png) Fault simulator | ![Root cause](docs/screenshots/root-cause.png) Root cause analysis |

All 12 pages plus mobile views are in [docs/screenshots/](docs/screenshots/). They were captured from the running application with headless Chromium.

## 30. Verification status

Verified in the development environment (Ubuntu 24.04, Python 3.12.3, Node 22, PostgreSQL 16.15 + pgvector 0.6.0, Redis 7.0):

- Dataset generation, training and evaluation scripts run end to end; all numbers above come from those runs.
- Test suite: 64 passed + 1 skipped on SQLite; 65 passed on PostgreSQL + pgvector + Redis.
- Seeding, the Redis worker, and `scripts/run_demo.py` against the live API (fault → incident → correct top-1 → validated report → cited follow-up answer).
- Frontend type-check and production build; all 12 pages rendered in headless Chromium at desktop and mobile sizes with no console errors.
- The CI workflow's ML smoke-test commands on a clean copy of the repository.

**Not verified there** (no Docker daemon and no LLM/embedding API key were available):

- Building and running the Docker images / Compose stack (files are syntax-checked only).
- Calls to a real hosted LLM or embedding API. The request/response code paths are covered by tests with mocked HTTP responses; the first real call should be checked by you (see the guide, Phase 10).
- The GitHub Actions workflow on GitHub itself.

## 31. Known limitations

- **Synthetic data.** Failures in the simulator propagate only along the known dependency graph, so results are optimistic compared with real systems; the stress test (concurrent unrelated degradation) shows a drop from 0.948 to 0.821 Top-1.
- **Mock embeddings are lexical.** Without an embedding key, "semantic" search only matches shared words.
- **Fixed topology.** Six services with dependencies defined in code; ingested telemetry must use these service names.
- **No calibration.** Ranking scores are not probabilities.
- **Schema changes** to existing tables are not migrated automatically (no Alembic yet).
- **Single-tenant, no authentication.** Intended for local or demo use.

## 32. Future improvements

Alembic migrations; authentication; real datasets (LogHub logs, AIOps Challenge metrics); learned dependency discovery from traces; graph neural networks or causal discovery for RCA; probability calibration; LLM-as-judge evaluation of report quality with human ratings; streaming ingestion through an OpenTelemetry Collector; Kubernetes deployment.

## 33. Thesis documentation

- Thesis chapters 1–7, references and appendices: [docs/thesis/](docs/thesis/)
- Beginner implementation guide (16 phases): [docs/guide/IMPLEMENTATION_GUIDE.md](docs/guide/IMPLEMENTATION_GUIDE.md)
- Demo script, viva questions and resume bullets: [docs/demo_and_viva.md](docs/demo_and_viva.md)
- AWS deployment notes: [docs/aws_deployment.md](docs/aws_deployment.md)

License: MIT (see `LICENSE`; add your name).
