# Appendices

## A. Reproducing every result
```bash
python ml/generate_dataset.py          # seed 2026
python ml/train_anomaly_model.py
python ml/train_root_cause_model.py
python ml/evaluate.py
cd backend && pytest
```
Software versions: `backend/requirements.txt`, `frontend/package.json`. Hardware used: 1 CPU core, 3 GB RAM container; dataset generation 25 s, evaluation 34 s.

## B. API endpoints
Telemetry: `POST /api/telemetry/ingest`, `GET /api/telemetry`, `GET /api/telemetry/services`, `GET /api/telemetry/services/{name}`, `GET /api/telemetry/logs`, `GET /api/telemetry/traces`
Anomalies: `POST /api/anomalies/detect`, `GET /api/anomalies`, `GET /api/anomalies/{id}`
Incidents: `GET /api/incidents`, `GET /api/incidents/{id}`, `PATCH /api/incidents/{id}`, `POST /api/incidents/simulate`, `POST /api/incidents/{id}/analyze`, `GET /api/incidents/{id}/root-cause`, `POST /api/incidents/{id}/investigate`, `GET /api/incidents/{id}/investigation`, `POST|GET /api/incidents/{id}/chat`
Dashboard: `GET /api/dashboard/summary`, `/metrics`, `/service-health`, `/activity`
Other: `GET /api/jobs`, `GET /api/jobs/{id}`, `GET /api/simulations`, `GET /api/simulations/fault-types`, `GET /api/runbooks`, `GET /api/runbooks/{slug}`, `POST /api/runbooks/reindex`, `POST /api/runbooks/search`, `GET /api/evaluation`, `GET /api/health`, `GET /api/system/status`

## C. Configuration
See `.env.example` (every variable is documented inline).

## D. Sample data
`data/sample/telemetry_sample.csv`, `logs_sample.csv`, `spans_sample.csv`, `ground_truth_sample.json`: one DB-exhaustion scenario on payment-service.

## E. Screenshots
`docs/screenshots/` (12 desktop pages, 3 mobile views).
