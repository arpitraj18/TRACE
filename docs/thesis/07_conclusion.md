# Chapter 7: Conclusion and Future Scope

## 7.1 Achievements
TRACE implements the full path from telemetry to an explained incident: a reproducible fault-injection simulator with OpenTelemetry traces; two anomaly detectors compared experimentally; explainable correlation; an XGBoost ranker that outperformed simple baselines on held-out and stress-test incidents (Top-1 0.948 and 0.821 **[RESULTS: saved run]**); and a RAG assistant whose reports are categorised, cited and validated so that the language model cannot override the ML ranking or cite non-existent evidence. The system runs locally without paid services, has 65 automated tests, and includes a developer-oriented web interface.

## 7.2 Limitations
* Results are on synthetic data with propagation only along a known graph.
* Six services; fixed topology defined in code.
* Ranking scores are uncalibrated.
* Mock embeddings are lexical; real semantic retrieval requires an embedding API.
* Report quality was not evaluated with human raters in the base implementation.
* No authentication, schema migrations or horizontal scaling.

## 7.3 Future scope
* Evaluate on real or public telemetry (LogHub, AIOps Challenge data) and larger service graphs.
* Learn the dependency graph from traces instead of declaring it.
* Graph-based or causal RCA methods; learning-to-rank objectives; probability calibration.
* Human and LLM-assisted evaluation of report quality; measuring hallucination rates with and without validation.
* Streaming ingestion via an OpenTelemetry Collector; Alembic migrations; authentication; cloud deployment.

**[YOUR INPUT]** Add personal learning outcomes.
