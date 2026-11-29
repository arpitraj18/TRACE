# Architecture

## 1. Style: a modular monolith

TRACE is one FastAPI application organised into modules with one-way dependencies, plus a tiny worker process. This keeps deployment trivial (one image) while keeping the code as cleanly separated as microservices would be.

```
api/  ──►  services/  ──►  ml/ , genai/ , telemetry/  ──►  models/ , database/
(HTTP)     (use cases)     (algorithms, pure-ish code)       (persistence)
```

* `api/` only validates input, calls a service function and converts results with `serializers.py`.
* `services/` holds the use cases (detect a window, correlate, analyse an incident, run a simulation job).
* `ml/` works on **pandas DataFrames, not the database**. The same functions are imported by the offline scripts in `ml/` at the repository root, so training and live inference cannot diverge (a classic source of "training/serving skew").
* `genai/` contains provider clients, retrieval, evidence building, report validation and the LangGraph workflow.

## 2. Components

```mermaid
flowchart TB
  subgraph API["FastAPI (app/main.py)"]
    R1[/api/telemetry/*/]
    R2[/api/anomalies/*/]
    R3[/api/incidents/*/]
    R4[/api/dashboard/*/]
    R5[/api/runbooks/*/]
    R6[/api/jobs, /api/simulations/]
    R7[/api/evaluation, /api/system/status/]
  end
  subgraph Services
    TS[telemetry_service]
    AS[anomaly_service]
    IS[incident_service]
    RS[root_cause_service]
    SS[simulation_service]
    DS[dashboard_service]
    JB[jobs: inline thread or Redis queue]
    MR[ml_registry: loads artifacts once]
  end
  subgraph ML
    ST[statistical detector]
    IF[Isolation Forest]
    CR[correlation]
    FE[root_cause.features]
    XG[root_cause.model XGBoost]
  end
  subgraph GenAI
    WF[workflows.investigation LangGraph]
    EV[rag.evidence]
    RP[rag.report + validate]
    CH[rag.chat]
    HY[retrieval.hybrid]
    KN[rag.knowledge ingestion]
    PR[providers: LLM + embeddings]
  end
  R3 --> IS & RS & WF & CH & JB
  JB --> SS --> TS & AS & IS & RS
  AS --> ST & IF
  IS --> CR
  RS --> FE --> XG
  WF --> EV --> HY
  WF --> RP --> PR
  KN --> PR
```

## 3. Request flows

### Fault simulation (asynchronous)

```mermaid
sequenceDiagram
  participant UI
  participant API
  participant Redis
  participant Worker
  participant DB
  UI->>API: POST /api/incidents/simulate
  API->>Redis: RPUSH job id, SET job status
  API-->>UI: 202 Accepted {job}
  Worker->>Redis: BLPOP job
  Worker->>Worker: simulate() metrics, logs, spans
  Worker->>DB: store telemetry
  Worker->>DB: detect anomalies (both detectors)
  Worker->>DB: correlate → incidents
  Worker->>DB: XGBoost ranking → predictions
  Worker->>Redis: update steps + log after every step
  loop every 0.8 s
    UI->>API: GET /api/jobs/{id}
    API->>Redis: GET job
    API-->>UI: steps, log lines, result
  end
```

With `JOB_BACKEND=inline` the same job function runs in a thread inside the API and status lives in memory; nothing else changes.

### Investigation (synchronous)

```mermaid
sequenceDiagram
  participant UI
  participant API
  participant LG as LangGraph workflow
  participant DB
  participant LLM
  UI->>API: POST /api/incidents/{id}/investigate
  API->>LG: invoke({incident_id})
  LG->>DB: load incident, services, predictions (run RCA if missing)
  LG->>DB: hybrid search (pgvector <=> and to_tsquery), fused with RRF
  LG->>DB: metrics, logs, traces, deployments → numbered evidence
  LG->>LLM: system rules + evidence → JSON report (or mock template)
  LG->>LG: validate refs, categories, leading candidate, wording
  LG->>DB: INSERT investigation_reports
  API-->>UI: report + evidence + validation + workflow trace
```

## 4. Key design decisions

| Decision | Alternatives considered | Reason |
|---|---|---|
| Modular monolith | Microservices, Kafka | One developer; the problem is analytical, not about scale |
| Shared DataFrame ML code | Separate training/serving code | Prevents training/serving skew |
| Isolation Forest feeds incidents | Statistical detector | Measured: 9× fewer false incidents (E2), at the cost of recall |
| XGBoost classifier + sort | Learning-to-rank, GNN | Simple, explainable (native SHAP-style contributions), strong on tabular data |
| pgvector in PostgreSQL | Separate vector database | One database for everything; SQL joins; HNSW index |
| Hybrid retrieval with RRF | Vector only | Exact terms like "OOMKilled" matter in operations text |
| LangGraph with 5 fixed nodes | Autonomous agents | Deterministic, inspectable, easy to explain |
| Validator can override the LLM | Trust the LLM | The ML model, not the LLM, owns the root-cause ranking |
| httpx instead of vendor SDKs | Official SDKs | Fewer dependencies; every request is visible in the code |
| Redis list + worker | Celery | Celery adds brokers, beat, serialisation config; not needed for one job type |
| Data clock for dashboards | Wall clock | Seeded demo data stays visible days later |

## 5. Clocks

Telemetry timestamps are *simulated data time*. Processing events (incident opened, analysis done) use *wall-clock time*. Simulations fill the gap up to "now", so the two normally agree; the incident timeline nevertheless shows them in separate lists so they are never interleaved.
