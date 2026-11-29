# Chapter 5: Implementation

Each section names the source files so examiners can find the code.

## 5.1 Telemetry generation (`backend/app/telemetry/`)
`topology.py` defines six service profiles (baselines, endpoints, pool sizes) and the call graph. `simulator.py` generates 30-second samples with a daily load cycle, autocorrelated drift, Gaussian noise, benign spikes and global bursts. A `FaultSpec` (type, service, start, duration, intensity, ramp) changes the root service's metrics; callers are affected 0–1 samples later with attenuation 0.7 per hop; callees lose traffic proportional to upstream failures; optional distractor faults are applied without propagation. `tracing.py` creates spans with the OpenTelemetry SDK using explicit start/end times, an in-memory exporter and a seeded ID generator for reproducibility. Logs combine access logs, benign warnings and fault-specific templates that carry trace context.

## 5.2 Data preprocessing
Simulated or ingested telemetry is stored in PostgreSQL and reloaded into pandas DataFrames (`services/telemetry_service.py::load_frames`). Per-service normalisation happens inside the detectors: z-scores against rolling or training baselines with floored standard deviations (`ml/anomaly_detection/statistical.py::floored_std`).

## 5.3 Anomaly detection (`backend/app/ml/anomaly_detection/`)
`detect_statistical()` keeps a 20-sample window of normal values per service, excludes anomalous values from the baseline, and flags |z| > 3.5. `IsolationForestDetector` stores per-service baselines, fits a 200-tree forest on normal training data and sets the threshold at the 99.5th percentile. `ml/pipeline.py::score_metrics` runs both; `services/anomaly_service.py` stores flagged samples with their top metric and deviations.

## 5.4 Incident correlation (`backend/app/ml/correlation.py`)
`enrich_anomalies()` attaches failing trace IDs and the dominant error-log signature per service per sample. `correlate()` applies the four linking rules within a 2-minute gap, drops singleton groups, and builds title, summary, severity and per-service statistics. `services/incident_service.py::correlate_window` persists incidents and links anomalies.

## 5.5 Root-cause prediction (`backend/app/ml/root_cause/`)
`features.py::build_candidate_features` computes 13 features per service from metrics, detector scores, logs, deployments and the dependency map. `model.py::RootCauseModel` wraps `XGBClassifier` with class re-weighting, saves to JSON, ranks candidates and produces explanations from native SHAP contributions. Baselines are in the same file. Offline training (`ml/train_root_cause_model.py`) runs the full detection→correlation pipeline on each training scenario so the model learns from the same kind of incidents it sees online.

## 5.6 RAG and GenAI (`backend/app/genai/`)
Providers (`providers/llm.py`, `embeddings/providers.py`) use `httpx` and fall back to labelled mocks. `rag/chunking.py` and `rag/knowledge.py` handle ingestion with content hashing. `retrieval/hybrid.py` executes pgvector cosine search and PostgreSQL full-text search (Python fallbacks on SQLite) and fuses them with RRF. `rag/evidence.py` builds numbered evidence; `rag/report.py` holds the prompt, JSON parsing, mock template and validator; `workflows/investigation.py` wires five LangGraph nodes; `rag/chat.py` handles follow-up questions and citation checking.

## 5.7 Backend (`backend/app/`)
FastAPI with Pydantic schemas (`schemas/api.py`), central error handling (`main.py`), SQLAlchemy 2 models (`models/entities.py`) with portable UTC and vector column types, idempotent initialisation (`database/init_db.py`) and a background job system (`services/jobs.py`, `worker.py`) backed by Redis or an in-process thread. The simulation job reports CI-style steps.

## 5.8 Frontend (`frontend/src/`)
React 18 + TypeScript + Vite. Typed API client (`services/api.ts`) mirrors the backend schemas (`types/api.ts`). A small `useApi` hook handles loading, errors and polling. Reusable components include the layout shell, labels, tabs, toasts, confirmation dialog, charts (Recharts), incident timeline, root-cause ranking with contribution bars, report view with clickable evidence references, chat panel and job log. Twelve pages, responsive down to phone width.

## 5.9 Testing and CI
65 Pytest tests (unit, integration, API, ML integrity, GenAI with mocked HTTP), runnable on SQLite or PostgreSQL. GitHub Actions runs both configurations, an ML smoke test and the frontend build.

**[YOUR INPUT]** Add 2–3 short code listings you can explain line by line in the viva (suggested: the z-score loop, `build_candidate_features` for one feature, and the validator's leading-candidate check).
