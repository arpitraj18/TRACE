# Demo script, viva preparation and resume bullets

## 1. Before the demo (10 minutes earlier)

```bash
docker compose -f infrastructure/docker-compose.yml up -d db redis
source .venv/bin/activate
python scripts/seed_database.py --reset --yes --demo      # fresh history ending 20 minutes ago
cd backend && uvicorn app.main:app --port 8000             # terminal 1
cd frontend && npm run dev                                 # terminal 2
```
Open http://localhost:5173 and http://localhost:8000/docs in two tabs. Zoom the browser to 110–125% for the projector. Decide in advance whether you demo in mock mode (always works) or with a real LLM (check your key works the same morning).

## 2. Six-minute demo

| Time | Show | Say |
|---|---|---|
| 0:00 | Overview | "Six services of a checkout platform, simulated. TRACE turns their metrics, logs and traces into explained incidents. Shaded areas are past incidents." |
| 0:40 | Fault Simulator: DB connection exhaustion → payment-service, 5 min, 0.85 → Run | "I'm breaking the payment database pool on purpose, so we know the right answer. The job runs like a CI pipeline: generate telemetry, store, detect, correlate, rank." |
| 1:30 | Result notice → open the incident | "Ground truth was payment-service; the model ranked payment-service first. The model never sees the ground truth; it's shown only for evaluation." |
| 2:00 | Incident: observed facts + chart | "Payment latency rose first; order-service followed because it calls payment. Order-service has more errors, but it's a victim." |
| 2:40 | Root-cause section | "XGBoost scores each service. Green bars push the score up: none of payment's dependencies failed, it had the most anomalous samples, it failed first. These are ranking scores, not probabilities." |
| 3:30 | Generate investigation report | "Five LangGraph steps: load context, retrieve runbooks and past incidents, build numbered evidence, generate, validate. Every statement is labelled observed, ML prediction, hypothesis or action, and cites evidence." Click an evidence ID. |
| 4:30 | Grounding checks | "The validator removes invented references and forces the leading candidate to match the model. The language model explains; it doesn't decide." |
| 5:00 | Ask "Have similar incidents happened before?" | "It retrieves INC-0001, a payment pool incident we resolved earlier, because resolved incidents become searchable history." |
| 5:30 | Model Evaluation | "On 77 unseen test incidents: Top-1 94.8% versus 84.4% for the best simple rule, and 82.1% versus 58.3% when another service fails at the same time." |

## 3. Backup plan

* Simulation not detected (rare at intensity 0.85): open an existing incident from the seed; mention that low-intensity faults are realistically missed.
* LLM call fails: TRACE automatically shows the labelled template report; say so.
* Frontend fails: run `python scripts/run_demo.py` in a terminal; it performs the same flow and prints each step.
* Everything fails: show `docs/screenshots/` and `evaluation/results/results.md`.

## 4. Viva questions with short answers

**Problem and design**
1. *Why not just use Grafana or Datadog?* They display telemetry and alert on thresholds; TRACE adds grouping, origin ranking and evidence-grounded explanation. TRACE is a research prototype, not a replacement.
2. *Why a modular monolith?* One developer, analytical workload; microservices would add deployment complexity without benefit. Modules have one-way dependencies, so splitting later is possible.
3. *Why separate ML and GenAI responsibilities?* The ML ranking is measurable against ground truth; an LLM's free-form judgment is not, and it can hallucinate. So ML decides and is evaluated; the LLM explains with citations.

**Data**
4. *Why synthetic data?* RCA evaluation needs the true root of every incident; controlled fault injection provides it. Limitation: realism depends on the simulator.
5. *How did you avoid data leakage?* Split by scenario (GroupKFold for CV), Isolation Forest trained only on normal training data, stress scenarios never used for training, and a test asserts the splits are disjoint.
6. *Your first model scored 100%. What did you do?* Treated it as a warning sign. No leakage was found; the simulator was too clean (failures always propagated one sample later). I added same-sample propagation, gradual onset and concurrent distractors; scores dropped to credible levels and the baselines' weaknesses became visible.

**Detection and correlation**
7. *Explain Isolation Forest.* Random trees with random splits; anomalies are isolated in fewer splits; the average path length gives the score.
8. *Why is Isolation Forest's recall lower but it's still the default?* It flags fewer samples but produces about 9× fewer false incidents and purer incidents; for on-call engineers false incidents are costly. This is a measured trade-off (E1, E2).
9. *Why exclude anomalous values from the z-score baseline?* Otherwise a long incident becomes the new normal and detection stops.
10. *How does correlation decide two anomalies belong together?* Within 2 minutes and same service, direct dependency, shared error trace, or same error-log template; groups of one are dropped.

**Root cause**
11. *Why XGBoost?* Strong on small tabular datasets, handles feature interactions, fast, and gives per-prediction contributions for explanations.
12. *Most important features?* Anomaly score (44% of gain), anomaly count (16%), time since first anomaly (11%), anomalous dependencies (9%).
13. *What is MRR?* Mean of 1/rank of the true root; 1 if always first, 0.5 if always second.
14. *Why call the outputs ranking scores?* XGBoost outputs are not calibrated probabilities; with six candidates the order is what matters.
15. *Where does it fail?* Unseen memory leaks (0.778 Top-1): gradual onset makes the root look less distinctive. Also concurrent failures reduce accuracy (0.821).
16. *Would this work on a real system?* Probably with lower accuracy: real systems have hidden dependencies, missing data and noisier signals. That is the main threat to validity.

**GenAI**
17. *What is RAG?* Retrieve relevant documents from your own knowledge base, put them in the prompt, and ask the model to answer from them.
18. *What are embeddings?* Vectors representing meaning; similar texts have high cosine similarity.
19. *Why hybrid retrieval?* Vectors capture meaning; full-text search catches exact terms (service names, error codes). Reciprocal Rank Fusion merges the two rankings without comparing incompatible scores.
20. *Chunk size and overlap?* 800 characters keeps one topic per chunk; 150-character overlap keeps sentences intact across boundaries.
21. *How do you prevent hallucination?* Evidence is built by code from the database with IDs; the prompt forbids unsupported claims; the validator removes unknown references, relabels uncited facts, flags overconfident wording and enforces the ML top-1. It reduces risk; it does not guarantee truth.
22. *Why LangGraph for five sequential steps?* It makes the workflow explicit and inspectable (per-node timings in each report) with no autonomous agent behaviour.
23. *What does mock mode do?* Without keys, template reports and answers built only from evidence, clearly labelled; embeddings fall back to lexical hashing.

**Engineering**
24. *How is the system tested?* 65 tests: unit, integration, API, ML integrity and GenAI with mocked HTTP; run on SQLite and PostgreSQL in CI.
25. *Why Redis instead of Celery?* One job type; a Redis list plus a worker is about 100 lines and easy to explain.
26. *How do frontend and backend stay consistent?* Pydantic schemas define responses; `frontend/src/types/api.ts` mirrors them and TypeScript checks every usage.

## 5. Resume bullets (only implemented and measured facts)

* Built **TRACE**, an incident detection and root-cause analysis platform (FastAPI, PostgreSQL/pgvector, Redis, React/TypeScript), with a fault-injection simulator producing 200K+ labelled metric samples across 372 scenarios and 65 automated tests running in GitHub Actions CI.
* Engineered 13 graph-aware features and trained an XGBoost ranker that identified the root-cause service in **94.8%** of held-out synthetic incidents (Top-1) versus 84.4% for the best heuristic baseline, and **82.1%** versus 58.3% under concurrent unrelated failures, using scenario-level splits to prevent leakage.
* Implemented a RAG investigation assistant (LangGraph, hybrid pgvector + full-text retrieval with Reciprocal Rank Fusion) whose validator enforces evidence citations and prevents the LLM from overriding the ML ranking; runs in a clearly labelled mock mode without API keys.

Say "synthetic" or "simulated" if asked about the data; never present these as production results.
