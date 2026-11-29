# TRACE: step-by-step implementation and execution guide

This guide assumes you know Python and databases but have never used the ML, GenAI or infrastructure parts of this project. Work through the phases in order. Each phase answers: **what** we build, **why**, which **files**, which **commands**, the **expected output**, how to **verify**, **common errors**, and the **concepts** to understand before moving on.

Commands are shown for macOS/Linux. On Windows, use PowerShell, and replace `source .venv/bin/activate` with `.venv\Scripts\Activate.ps1`, `cp` with `copy`, and `python3` with `python`. WSL2 (Ubuntu on Windows) also works and lets you use every command exactly as written.

---

## Phase 1: Environment setup

**What / why.** Install the tools TRACE needs. Python runs the backend and ML; Node.js builds the frontend; Git stores your code; Docker runs PostgreSQL and Redis without installing them by hand.

**Steps.**
1. **Python 3.12**: download from https://www.python.org/downloads/ (Windows: tick "Add python.exe to PATH"). Check: `python3 --version` → `Python 3.12.x`.
2. **Node.js 22 LTS**: https://nodejs.org/. Check: `node --version` → `v22.x`, `npm --version`.
3. **Git**: https://git-scm.com/downloads. Check: `git --version`.
4. **Docker Desktop**: https://www.docker.com/products/docker-desktop/. Start it, then check `docker compose version`.
5. **A code editor**: VS Code with the Python and ESLint extensions is a good choice.

**Virtual environment.** A virtual environment (venv) is a private folder of Python packages for one project, so TRACE's versions do not clash with other projects:
```bash
cd TRACE
python3 -m venv .venv
source .venv/bin/activate      # your prompt now starts with (.venv)
```
Activate it in every new terminal before running Python commands.

**Environment variables.** Settings such as the database address and API keys are not written in code; they come from *environment variables*. TRACE reads them from a file named `.env` in the repository root (loaded by `pydantic-settings` in `backend/app/core/config.py`). `.env` is listed in `.gitignore`, so secrets never reach GitHub.

**Common errors.** `python3: command not found` on Windows → use `python`. Docker "cannot connect to the daemon" → Docker Desktop is not running. PowerShell refuses to run `Activate.ps1` → run `Set-ExecutionPolicy -Scope CurrentUser RemoteSigned` once.

**Concepts.** PATH, virtual environment, environment variable, container.

---

## Phase 2: Repository setup

**What / why.** Get the code and install its libraries.

```bash
git clone <your-repo-url> TRACE && cd TRACE
python3 -m venv .venv && source .venv/bin/activate
pip install -r backend/requirements.txt          # 2-5 minutes
cp .env.example .env
cd frontend && npm install && cd ..              # 1-2 minutes
```
(`./scripts/setup.sh` does all of this on macOS/Linux.)

**Expected output.** pip ends with `Successfully installed ...`; npm ends with `added N packages`.

**Folder tour.** Read `README.md` section 12. The most important idea: `backend/app/ml/` contains the ML code used by both the API and the training scripts in `ml/`.

**Important configuration files.**
| File | Purpose |
|---|---|
| `.env` | Your settings (copied from `.env.example`, which explains every line) |
| `backend/requirements.txt` | Exact Python package versions |
| `frontend/package.json` | Frontend packages and scripts (`npm run dev`, `npm run build`) |
| `frontend/vite.config.ts` | Dev server; forwards `/api` to the backend on port 8000 |
| `infrastructure/docker-compose.yml` | PostgreSQL, Redis and (optionally) the whole app |

**Common errors.** `error: externally-managed-environment` → you forgot to activate the venv. XGBoost install fails on an old Mac → update pip (`pip install --upgrade pip`). `npm ERR! EACCES` → do not use `sudo`; fix your npm folder permissions or use nvm.

---

## Phase 3: Database setup

**What / why.** PostgreSQL stores everything; the pgvector extension adds a `vector` column type for embeddings; Redis queues background jobs.

```bash
docker compose -f infrastructure/docker-compose.yml up -d db redis
docker compose -f infrastructure/docker-compose.yml ps          # both "healthy"
python scripts/seed_database.py --demo
```

**What the seed script does.** Runs `init_db()` (creates the `vector` extension, all 15 tables, the HNSW vector index and the full-text index), inserts the six services, reads and embeds the 14 knowledge documents, then runs six simulations to create about two hours of history with three incidents.

**Expected output (abridged).**
```
Services ready; knowledge base: 14 documents, 65 chunks (14 (re)embedded)
-> Simulation 2/6: db_connection_exhaustion on payment-service
   Created 1 incident(s) using isolation_forest anomalies: INC-0001
   Ground truth root cause: payment-service. Model top-1: payment-service (correct)
...
Done. Incidents in database: 3
```

**Verify.** `docker compose -f infrastructure/docker-compose.yml exec db psql -U trace -c "\dt"` lists the tables; `... -c "select count(*) from telemetry_records"` returns a few thousand rows.

**Common errors.** `connection refused` on port 5432 → the db container is not running, or another PostgreSQL already uses 5432 (stop it or change the port mapping and `DATABASE_URL`). `type "vector" does not exist` → you are pointing at a PostgreSQL without pgvector; use the `pgvector/pgvector:pg16` image. "Telemetry already exists; skipping demo history" → expected on a second run; use `--reset --yes` to start fresh.

**Concepts.** Table, foreign key, index, extension, idempotent script. Read `docs/database_schema.md`.

---

## Phase 4: Backend

**What / why.** FastAPI exposes the system over HTTP so the frontend (and you) can use it.

```bash
cd backend
uvicorn app.main:app --reload --port 8000
```
**Expected output:** `TRACE API started (LLM=mock, embeddings=mock, jobs=inline)` and `Uvicorn running on http://127.0.0.1:8000`.

**Verify with Swagger.** Open http://localhost:8000/docs. Try in order:
1. `GET /api/health` → `{"status": "ok"}`
2. `GET /api/system/status` → see which models are loaded and that the LLM is in mock mode
3. `GET /api/incidents` → three incidents
4. `GET /api/incidents/1/root-cause` → ranked services with scores and explanations

**How a request flows.** `app/api/incidents.py` (route) → `app/services/incident_service.py` (logic) → SQLAlchemy models → PostgreSQL; the response is shaped by Pydantic schemas in `app/schemas/api.py`. Errors raised as `NotFoundError` become HTTP 404 in one place (`app/main.py`).

**Common errors.** `ModuleNotFoundError: app` → run uvicorn from inside `backend/`. Port 8000 busy → `--port 8001` and set `VITE_API_PROXY=http://localhost:8001` for the frontend.

**Concepts.** REST endpoint, HTTP status codes (200, 201, 202, 400, 404, 422, 500), request validation, dependency injection (`Depends(get_db)` gives each request a database session).

---

## Phase 5: Telemetry

**What / why.** The models need data where the right answer is known.

```bash
python ml/generate_dataset.py          # about 25 seconds
head -5 data/sample/telemetry_sample.csv
cat data/sample/ground_truth_sample.json
```
**Expected output:** a JSON summary ending with `"scenarios_total": 372`.

**Understand the format.** Read `docs/ml_methodology.md` sections 2–3 (simulator and data dictionary). Open `data/sample/telemetry_sample.csv` in a spreadsheet, filter `service = payment-service`, and plot `db_connections`: you will see it jump to 50 (the pool limit) during the fault window given in the ground-truth file.

**Run the simulator directly.**
```bash
cd backend
python -c "
from datetime import datetime, timezone
from app.telemetry.simulator import simulate, FaultSpec
r = simulate(datetime(2026,1,1,tzinfo=timezone.utc), 60, FaultSpec('cpu_spike','auth-service',30,10,0.9), seed=1)
print(r.metrics[r.metrics.service=='auth-service'][['timestamp','cpu_usage','latency_ms','gt_role']].iloc[25:40])
print(r.ground_truth['expected_propagation'])"
```

**Concepts.** Time series, ground truth, fault injection, propagation through a dependency graph, OpenTelemetry trace/span/parent span.

---

## Phase 6: Anomaly detection

**What / why.** Turn thousands of samples into a few "this looks wrong" flags.

```bash
python ml/train_anomaly_model.py
```
**Expected output:** `"training_rows": 53652`, a `threshold` near 0.57.

**Try both detectors on one scenario.**
```bash
cd backend
python -c "
from datetime import datetime, timezone
from app.telemetry.simulator import simulate, FaultSpec
from app.ml.pipeline import score_metrics
from app.services.ml_registry import get_detector
r = simulate(datetime(2026,1,1,tzinfo=timezone.utc), 80, FaultSpec('high_latency','payment-service',40,12,0.8), seed=3)
m = r.metrics.drop(columns=['gt_anomaly','gt_role'])
s = score_metrics(m, get_detector())
d = m.join(s)[lambda x: x.service=='payment-service']
print(d[['timestamp','latency_ms','stat_score','stat_flag','if_score','if_flag']].iloc[35:55])"
```
Compare where each detector starts and stops flagging.

**Concepts to understand first:** z-score, threshold, anomaly score, Isolation Forest, precision/recall trade-off (`docs/ml_methodology.md` section 9).

---

## Phase 7: Incident correlation

**What / why.** One failure causes many anomalies; engineers want one incident.

**Run it via the API.** In Swagger: `POST /api/anomalies/detect` with `{"minutes": 60, "correlate": true}`. Then `GET /api/incidents/{id}` and look at `affected` (services, first anomaly, counts) and `timeline`.

**Read the code.** `backend/app/ml/correlation.py` (about 150 lines). Find the four linking rules and the `min_anomalies` noise filter. Unit tests in `backend/tests/test_correlation.py` show each rule in isolation.

**Concepts.** Event correlation, time window, dependency graph, trace ID, log template.

---

## Phase 8: Root-cause ML

**What / why.** Rank which service most likely started the incident.

```bash
python ml/train_root_cause_model.py
```
**Expected output:** `training_incidents: 175`, followed by feature importances.

**Look at the features.** `data/processed/rca_features_train.csv` has one row per (incident, service) with `label = 1` for the true root. Sort by `scenario_id` and compare the root row with the others: the root usually has `anomalous_dependencies = 0` and `num_downstream_failures > 0`.

**Evaluate.**
```bash
python ml/evaluate.py
cat evaluation/results/results.md
```
Expect XGBoost Top-1 = 0.948 on the test split (deterministic for seed 2026 and the pinned library versions).

**Understand a prediction.** `GET /api/incidents/1/root-cause`. `contributions` shows how much each feature pushed that service's score up (positive) or down (negative); the UI draws these as green and red bars.

**Concepts.** Feature engineering, label, train/test split by group, data leakage, XGBoost, ranking score vs probability, Top-k, MRR, baseline.

---

## Phase 9: Embeddings and retrieval

**What / why.** Find the runbooks and past incidents relevant to an incident.

1. Read a runbook: `data/runbooks/database-connection-exhaustion.md`.
2. See its chunks: `GET /api/runbooks/database-connection-exhaustion` (chunk count) or the Documentation page.
3. Test retrieval: `POST /api/runbooks/search` with `{"query": "Timeout acquiring DB connection from pool"}`. Each hit shows `vector_rank`, `keyword_rank` and `rrf_score`.
4. Re-ingest after editing a runbook: `POST /api/runbooks/reindex` (only changed documents are re-embedded).

**Mock vs real embeddings.** Without a key the vectors come from word hashing, so a query using different words than the runbook ("no free database connections") will find less. With `EMBEDDING_PROVIDER=openai` it will match by meaning. Try the same query before and after configuring a key; this is a good experiment for your thesis.

**Concepts.** Embedding, cosine similarity, chunk size and overlap, HNSW index, full-text search, Reciprocal Rank Fusion. Read `docs/genai_rag.md` sections 2–3.

---

## Phase 10: GenAI

**What / why.** Explain the ML findings with cited evidence.

1. **Mock mode first.** Swagger: `POST /api/incidents/1/investigate`. Note `mode: "mock"`, the `notice`, the evidence list (E, L, P, D, H items), `validation.checks`, and `workflow_trace` (five nodes with timings).
2. **Configure a real LLM (optional).** Obtain an API key from your chosen provider's console (it may require adding a payment method; check its pricing and set a spending limit). In `.env`:
   ```
   LLM_PROVIDER=anthropic          # or openai
   LLM_API_KEY=...
   LLM_MODEL=<a model id your key can use, from the provider's model list>
   ```
   Restart the backend. Settings page → LLM shows the provider and model.
3. **Generate a real report** and compare with the mock one. Check: does every statement cite IDs? Did validation repair anything (`warnings`)? Is the leading candidate the model's top-1?
4. **Follow-up questions.** In the UI or `POST /api/incidents/1/chat` with `{"message": "Why was payment-service ranked first?"}`. Answers cite IDs like `[P2]`.

**Common errors.** HTTP 401 → wrong key. HTTP 404/400 mentioning the model → the model id is not available to your key. Timeouts → raise `LLM_TIMEOUT_SECONDS`. If the LLM fails, TRACE falls back to the labelled template and shows the error in the report notice. If the model rejects `temperature`, set `LLM_TEMPERATURE=-1`.

**Concepts.** RAG, prompt, hallucination, grounding, structured (JSON) output, LangGraph node/edge/state.

---

## Phase 11: Frontend

```bash
cd frontend
npm run dev            # http://localhost:5173
```
**Tour.** Overview (system health, charts with incident windows, service table, activity) → Incidents (issue-style list, filters, search) → an incident (observed facts, ranking with contributions, evidence, AI report, chat) → Root Cause Analysis → AI Investigations → Model Evaluation (reads `/api/evaluation`) → Fault Simulator → Documentation (browse and test retrieval) → Settings.

**Code structure.** `src/services/api.ts` (all HTTP calls, typed), `src/types/api.ts` (mirror of the backend schemas), `src/hooks/useApi.ts` (loading/error/data state with optional polling), `src/components/` (reusable pieces), `src/pages/` (one file per route), `src/styles/global.css` (design tokens as CSS variables).

**Verify.** `npx tsc -b` (type check) and `npm run build` must succeed. Press `/` to focus search; resize the window below 820 px to see the mobile layout.

**Common errors.** Pages show "Cannot reach the TRACE API" → the backend is not running on port 8000. Blank page → open the browser console (F12) and read the error.

---

## Phase 12: Complete demo (rehearse until it takes 6 minutes)

1. Overview: system healthy, three existing incidents.
2. Fault Simulator: `db_connection_exhaustion` → `payment-service`, 5 min, intensity 0.85 → **Run simulation**. Narrate the steps as they stream.
3. Click the incident link. Show observed facts and the latency chart.
4. Root-cause section: payment-service ranked first; explain two contribution bars; point at "injected fault" matching.
5. **Generate investigation report**; show categories, click an evidence ID, show grounding checks.
6. Ask "Have similar incidents happened before?": the resolved INC-0001 appears as history.
7. Model Evaluation: Top-1 0.948 vs baselines; stress test 0.821; explain why perfect scores were avoided.

Command-line alternative: `python scripts/run_demo.py`. The full script and backup plan are in `docs/demo_and_viva.md`.

---

## Phase 13: Testing and evaluation

```bash
cd backend && pytest                      # 64 passed, 1 skipped
docker compose -f ../infrastructure/docker-compose.yml exec db createdb -U trace trace_test
TEST_DATABASE_URL=postgresql+psycopg://trace:trace@localhost:5432/trace_test \
TEST_REDIS_URL=redis://localhost:6379/1 pytest   # 65 passed
cd .. && python ml/evaluate.py
```
Charts appear in `evaluation/charts/`; numbers in `evaluation/results/results.md`. Save a copy of `evaluation/results/` with the date before changing anything; thesis tables must match a saved run. `docs/testing.md` explains each test file.

---

## Phase 14: GitHub preparation

1. Create an empty GitHub repository (no README).
2. `git init && git add . && git commit -m "TRACE initial version" && git branch -M main && git remote add origin <url> && git push -u origin main`
3. Check `.env` was **not** committed (`git ls-files | grep .env` should show only `.env.example`).
4. The **Actions** tab runs `.github/workflows/ci.yml`: backend tests on SQLite and PostgreSQL, an ML smoke test, and the frontend build. Fix anything red.
5. Screenshots are in `docs/screenshots/`; retake them after UI changes (any screenshot tool, browser at 1440×900).
6. Add your name to `LICENSE` and replace `<your-repo-url>` in the README.

---

## Phase 15: Thesis preparation

1. Read `docs/thesis/README.md` (chapter map and what still needs your input).
2. Chapters 1–7 are drafts based on the implemented system. Sections marked **[YOUR INPUT]** need university formatting, your own words, or your own experiments.
3. Copy result tables from `evaluation/results/results.md` of the run you will defend, and keep that run's JSON as an appendix.
4. Diagrams: the Mermaid diagrams in `docs/architecture.md` render on GitHub; export them as images with https://mermaid.live for Word/LaTeX.
5. Verify every reference in `docs/thesis/references.md` (DOI or arXiv link) and format them in your university's style.
6. Suggested extra experiments (each can be a thesis subsection): real vs mock embeddings on retrieval quality; varying `STATISTICAL_THRESHOLD`; removing graph features (ablation); LLM report quality rated by classmates.

---

## Phase 16: Optional AWS deployment

Read `docs/aws_deployment.md`. Summary: the cheapest reliable option is one EC2 instance running the Docker Compose stack, with only the UI port open to your IP, a billing alarm, and the instance stopped when not in use. Estimate the cost first with the AWS Pricing Calculator. Managed services (ECS Fargate, RDS with pgvector, ElastiCache, S3 + CloudFront) are documented as the production path but cost more.
