# Chapter 4: System Design

Diagrams are written in Mermaid. Render them on GitHub or at https://mermaid.live and export as PNG/SVG for the report.

## 4.1 Architecture
See `docs/architecture.md` section 2 (component diagram) and the README architecture diagram. TRACE is a modular monolith: API layer → service layer → ML/GenAI/telemetry modules → persistence.

## 4.2 Data flow
```mermaid
flowchart LR
  T[Telemetry] --> S[(Storage)] --> D[Detection: z-score, Isolation Forest] --> A[(Anomalies)]
  A --> C[Correlation] --> I[(Incidents)] --> F[Feature engineering] --> X[XGBoost ranking] --> P[(Predictions)]
  P --> E[Evidence builder]
  K[(Knowledge chunks)] --> R[Hybrid retrieval] --> E
  E --> G[Report generation] --> V[Validation] --> Rep[(Reports)]
```

## 4.3 Use cases
```mermaid
flowchart LR
  Eng((Engineer))
  Eng --> UC1[View system overview]
  Eng --> UC2[Simulate a fault]
  Eng --> UC3[Browse and filter incidents]
  Eng --> UC4[Inspect root-cause ranking]
  Eng --> UC5[Generate investigation report]
  Eng --> UC6[Ask follow-up questions]
  Eng --> UC7[Resolve incident]
  Eng --> UC8[Review model evaluation]
  Ext((Telemetry source)) --> UC9[Ingest telemetry]
```

## 4.4 Class diagram (core domain and ML)
```mermaid
classDiagram
  class Service { name; dependencies }
  class Incident { title; severity; status; start_time; end_time; number() }
  class IncidentService { first_anomaly_at; anomaly_count; max_score; top_metric }
  class Anomaly { timestamp; method; score; threshold; top_metric }
  class RootCausePrediction { rank; score; features; contributions; explanation }
  class InvestigationReport { mode; report; evidence; validation }
  class IsolationForestDetector { fit(normal); score(metrics); save(); load() }
  class RootCauseModel { fit(X,y); rank(candidates); contributions(X) }
  class EvidenceBundle { items; top_candidate; to_prompt() }
  Incident "1" --> "*" IncidentService
  IncidentService --> Service
  Incident "1" --> "*" Anomaly
  Incident "1" --> "*" RootCausePrediction
  Incident "1" --> "*" InvestigationReport
  RootCauseModel ..> RootCausePrediction : produces
  IsolationForestDetector ..> Anomaly : produces
  EvidenceBundle ..> InvestigationReport : grounds
```

## 4.5 Sequence diagrams
Fault simulation (asynchronous) and investigation (synchronous) are in `docs/architecture.md` section 3.

## 4.6 Database design
ER diagram and table descriptions: `docs/database_schema.md`.

## 4.7 ML pipeline design
1. Simulator → scenarios with ground truth (Chapter 6).
2. Isolation Forest fitted on normal training data; threshold = 99.5th percentile.
3. Correlation turns anomalies into incidents.
4. For each incident, 13 features per service; label = injected root.
5. XGBoost classifier; services sorted by score; baselines for comparison.
6. Shared code for training and inference (`backend/app/ml/`).

## 4.8 RAG pipeline design
Ingestion → heading-aware chunking (800/150) → embeddings → pgvector + GIN full-text index → hybrid retrieval with RRF → numbered evidence → report (LLM or template) → validation. Details: `docs/genai_rag.md`.

## 4.9 User interface design
A GitHub-inspired dark interface chosen because the users are developers: issue-style incident lists, an issue-detail layout with a contextual sidebar, Actions-style job logs for the simulator and Insights-style evaluation charts. Design tokens (colours, type) are CSS variables in `frontend/src/styles/global.css`. Screenshots: `docs/screenshots/`.
