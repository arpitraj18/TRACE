# Chapter 3: System Analysis and Requirements

## 3.1 Existing approaches
| Approach | Strength | Limitation |
|---|---|---|
| Threshold alerts on dashboards | Simple, familiar | Alert storms; no grouping; no origin |
| Log search tools | Detailed evidence | Manual; requires knowing what to search |
| Tracing UIs | Show request paths | One request at a time; no aggregate ranking |
| Research RCA algorithms [2], [20] | Automated localisation | Often not integrated with explanation or knowledge |
| LLM chat assistants [3] | Natural-language help | Risk of unsupported claims; root cause not grounded in telemetry |

## 3.2 Proposed system
A pipeline from telemetry to explained incidents: detection → correlation → ML ranking → RAG explanation, with a web UI, a fault simulator for experiments and demonstrations, and a mock mode so the system runs without paid APIs.

## 3.3 Functional requirements
| ID | Requirement |
|---|---|
| FR1 | Generate normal and faulty telemetry for six services with ground truth, via UI, API and CLI |
| FR2 | Ingest metrics, logs, spans and deployments through a REST API with validation |
| FR3 | Detect anomalies with two methods and store scores, thresholds and the responsible metric |
| FR4 | Group related anomalies into incidents with severity, status and affected services |
| FR5 | Rank root-cause candidates per incident with scores, feature contributions and explanations |
| FR6 | Retrieve relevant runbooks and historical incidents using hybrid search |
| FR7 | Generate a structured investigation report with categorised, cited statements and validation results |
| FR8 | Answer follow-up questions about an incident with evidence references |
| FR9 | Let users list, filter, search, view and resolve incidents |
| FR10 | Show model evaluation results produced by the evaluation script |
| FR11 | Operate in a clearly labelled mock mode when no API keys are configured |

## 3.4 Non-functional requirements
| ID | Requirement | How TRACE meets it |
|---|---|---|
| NFR1 Reproducibility | Same seed → same data and results | Seeded simulator, OTel ID generator and models |
| NFR2 Explainability | Users can see why a result was produced | Top metric per anomaly, correlation link reasons, per-feature contributions, evidence IDs |
| NFR3 Honesty | No fabricated evidence or results | Validator, mock labels, results read from files |
| NFR4 Performance | Runs on an ordinary laptop | Dataset in ~25 s, simulation job in a few seconds, test suite in ~5 s |
| NFR5 Maintainability | Clear modules, typed code, tests | Modular monolith, type hints, 65 tests, CI |
| NFR6 Security | No secrets in code | Environment variables, `.env` ignored by Git, keys never sent to browser |
| NFR7 Usability | Familiar developer UI | GitHub-inspired interface, loading/empty/error states, keyboard focus |
| NFR8 Portability | Runs locally and in containers | Docker Compose; SQLite fallback for tests |

## 3.5 Feasibility analysis
* **Technical:** all components use mature open-source libraries; no GPU is needed.
* **Economic:** zero cost in mock mode; optional LLM usage is pay-per-use. **[YOUR INPUT]** estimate cost for your planned number of reports using your provider's current pricing.
* **Operational:** one command starts the stack; demo history is seeded automatically.
* **Schedule:** **[YOUR INPUT]** add your semester timeline (e.g. a Gantt chart).
