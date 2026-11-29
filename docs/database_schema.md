# Database schema

PostgreSQL 16 with the `vector` extension (pgvector). Tests can also run on SQLite thanks to two portable column types in `app/database/session.py`:

* `UTCDateTime`: always stores and returns timezone-aware UTC timestamps.
* `EmbeddingVector(dim)`: a real `vector(dim)` column on PostgreSQL, a JSON array on SQLite.

```mermaid
erDiagram
  services ||--o{ telemetry_records : has
  services ||--o{ logs : has
  services ||--o{ traces : has
  services ||--o{ deployments : has
  services ||--o{ anomalies : has
  simulation_runs ||--o{ telemetry_records : produced
  simulation_runs ||--o| incidents : "ground truth for"
  incidents ||--o{ incident_services : involves
  services ||--o{ incident_services : "appears in"
  incidents ||--o{ anomalies : groups
  incidents ||--o{ root_cause_predictions : ranked_by
  incidents ||--o{ investigation_reports : explained_by
  incidents ||--o{ conversations : discussed_in
  conversations ||--o{ messages : contains
  runbooks ||--o{ document_chunks : split_into
```

| Table | Purpose | Key columns and relationships | Indexes |
|---|---|---|---|
| `services` | The six monitored services | `name` (unique), `dependencies` (JSON list of names it calls) | unique name |
| `telemetry_records` | One metrics sample per service per 30 s | FK `service_id`, `timestamp`, six metric columns, `source`, FK `simulation_run_id` | unique (service_id, timestamp); (service_id, timestamp); timestamp |
| `logs` | Log lines | FK `service_id`, `severity`, `message`, `trace_id`, `span_id` | (service_id, timestamp); severity; trace_id |
| `traces` | Spans of distributed traces (OpenTelemetry model) | `trace_id`, `span_id`, `parent_span_id`, FK `service_id`, `duration_ms`, `status_code` | trace_id; (service_id, start_time) |
| `deployments` | Release events (feature "recent deployment") | FK `service_id`, `timestamp`, `version` | (service_id, timestamp) |
| `simulation_runs` | One fault-simulator execution and its ground truth | `fault_type`, `target_service`, `intensity`, window and fault times, `ground_truth` JSON, `incident_id` | job_id |
| `anomalies` | Samples flagged by a detector | FK `service_id`, `timestamp`, `method`, `score`, `threshold`, `top_metric`, metric values/deviations JSON, FK `incident_id` | unique (service_id, timestamp, method); timestamp; incident_id |
| `incidents` | Correlated groups of anomalies | `title`, `summary`, `start_time`, `end_time`, `severity`, `status`, `detection_method`, FK `simulation_run_id` | (status, start_time); severity |
| `incident_services` | Which services an incident involves (association table with data) | PK (incident_id, service_id), `first_anomaly_at`, `anomaly_count`, `max_score`, `top_metric` | PK |
| `root_cause_predictions` | Ranked candidates per incident | FK incident, FK service, `rank`, `score`, `model_name`, `features` JSON, `contributions` JSON, `explanation` | incident_id |
| `runbooks` | Knowledge documents: runbook, postmortem, resolved incident | `slug` (unique), `doc_type`, `content`, `content_hash`, `embedding_provider` | slug; doc_type |
| `document_chunks` | Retrieval units with embeddings | FK `runbook_id`, `chunk_index`, `heading`, `content`, `metadata` JSON, `embedding vector(1536)` | HNSW (embedding vector_cosine_ops); GIN to_tsvector('english', heading ‖ content) |
| `investigation_reports` | Generated reports with their evidence and validation | FK incident, `mode` (llm/mock), `provider`, `model`, `report`, `evidence`, `validation`, `workflow_trace` (all JSON) | incident_id |
| `conversations` | One follow-up thread per incident | FK incident | incident_id |
| `messages` | Questions and answers | FK conversation, `role`, `content`, `mode`, `evidence_refs` JSON, `grounded` | conversation_id |

## Why some data is JSON

Feature vectors, contributions, ground truth and reports are always read and written as a whole and never queried by their inner fields, so JSON columns avoid many tiny tables (avoiding over-normalisation, as required).

## Initialisation and migrations

`app/database/init_db.py` (called on API start-up and by the seed script) is idempotent:

1. `CREATE EXTENSION IF NOT EXISTS vector`
2. `Base.metadata.create_all()` creates missing tables, never drops data
3. creates the HNSW and GIN indexes with `IF NOT EXISTS`
4. checks that `document_chunks.embedding` still matches `EMBEDDING_DIM` and stops with instructions if not

**Limitation:** changing a column of an existing table is not migrated automatically. For a thesis prototype, `python scripts/seed_database.py --reset --yes` rebuilds everything. The production path is Alembic (`alembic init`, autogenerate from `Base.metadata`), listed under future work.

## Seed data

`scripts/seed_database.py` creates the six services, ingests the 14 authored knowledge documents, and with `--demo` runs six simulations (three faults) to create about two hours of history, three incidents, one investigation report and one resolved incident.
