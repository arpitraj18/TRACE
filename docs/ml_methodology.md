# Machine learning methodology

This document explains the data, every model, how they were evaluated, and what the results mean. Concepts are explained from the basics in section 9.

## 1. Why synthetic data

To measure whether a root-cause model is right, you must know the true root cause of every incident. Public datasets rarely give clean per-incident labels for metrics, logs and traces together, and they are hard to replay inside a local application. TRACE therefore generates its own dataset by **controlled fault injection**: we break a known service in a known way at a known time and record everything. This is standard practice for benchmarking (it is how fault-injection benchmarks for microservices are built), but it has a cost: the data is only as realistic as the simulator. Section 8.4 discusses this honestly.

Public datasets worth knowing (not required by TRACE): LogHub (https://github.com/logpai/loghub), a large collection of real system logs for log analytics research; and the AIOps Challenge 2020 data (https://github.com/NetManAIOps/AIops2020), metrics/traces from a competition. They could be used in future work to test log-based detection or to check the detectors on real metrics.

## 2. The simulator

* **Six services** with realistic baselines (e.g. auth 35 ms latency, order 210 ms) and a dependency graph: order calls auth, catalog, inventory, payment and notification; catalog calls inventory; payment calls auth.
* **Normal behaviour:** a slow daily load cycle, autocorrelated drift, Gaussian noise on every metric.
* **Benign noise events:** 1% chance per service per sample of a one-sample spike (CPU, latency or errors), and rare global load bursts that move every service together. These look anomalous but are not incidents.
* **Seven fault types:** CPU spike, memory leak, DB connection exhaustion, high latency, HTTP 500 spike, service crash, dependency timeout. Each changes specific metrics of the root service, ramping up over 1–4 samples, with intensity 0.4–1.0.
* **Propagation:** callers of a failing service are hurt 0–1 samples later (direct callers) and less strongly (×0.7 per hop). Services *called by* a failing service lose traffic in proportion to the failure rate.
* **Distractors:** in 30% of scenarios (and all stress-test scenarios) an unrelated service has its own local degradation overlapping the fault. It is anomalous but not the root cause.
* **Deployments:** the root service has a 45% chance of a deployment shortly before the fault, and any other service a 12% chance of an unrelated deployment, so "recently deployed" is a useful but imperfect clue.
* **Logs and traces:** normal access logs, benign warnings, fault-specific messages for the root and dependency-blaming messages for callers; one checkout trace and one browse trace per sample, created with the OpenTelemetry SDK with seeded IDs.

### Why the benchmark was made harder during development

The first version propagated failures with at least one sample of delay per hop. Result: the one-line rule "the earliest anomalous service is the root" scored 94% Top-1 and XGBoost scored 100%. A perfect score is a warning sign, not a success. After checking for data leakage (none found), the cause was identified as an unrealistically clean simulator, and two realistic effects were added: same-sample propagation and gradual fault onset. Later, concurrent unrelated degradations were added. This history is worth describing in the thesis: it shows the evaluation was designed to find weaknesses.

## 3. Data dictionary

`data/raw/telemetry.csv.gz` (one row per service per 30-second sample)

| Column | Type | Meaning |
|---|---|---|
| scenario_id | string | Scenario identifier, e.g. `S0042` |
| timestamp | ISO-8601 UTC | Start of the sample |
| service | string | One of the six service names |
| cpu_usage | float, % | CPU use of the container limit |
| memory_usage | float, % | Memory use of the container limit |
| latency_ms | float, ms | Mean request latency in the sample |
| error_rate | float, % | Percentage of requests that failed |
| request_count | float | Requests served in the sample |
| db_connections | float | Active database connections (bounded by the pool size) |
| gt_anomaly | bool | Ground truth: is this sample affected by an injected fault or distractor? |
| gt_role | string | `root`, `caller`, `callee`, `distractor` or `none` |

`logs.csv.gz`: scenario_id, timestamp, service, severity (INFO/WARN/ERROR/CRITICAL), message, trace_id, span_id.
`spans.csv.gz`: scenario_id, trace_id, span_id, parent_span_id, service, operation, start_time, duration_ms, status_code.
`deployments.csv.gz`: scenario_id, timestamp, service, version, description.
`processed/scenarios.json`: per scenario: seed, split, fault_type, root_service, intensity, fault_start/end, ramp_steps, affected_services (role, hops, delay), distractor, expected_propagation.
`processed/split.json`: lists of scenario IDs for `train`, `test` and `stress`.

### Dataset summary (seed 2026)

| Item | Value |
|---|---|
| Scenarios | 372 (336 with a fault, 36 normal) |
| Split | 200 train, 88 test, 84 stress test (evaluation only) |
| Scenarios with a concurrent distractor | 153 |
| Metric rows / log lines / spans | 200,880 / 211,835 / 334,800 |
| Anomalous rows (ground truth) | 7.57% |
| Generation time | about 25 s on one CPU core |

## 4. Train/test split and leakage

Rows from the same scenario are strongly correlated (consecutive samples of the same fault). If individual rows were split randomly, the test set would contain samples from incidents the model had already seen during training, and the score would measure memory instead of generalisation. This is **data leakage**. TRACE splits **by scenario**, stratified by fault type (70/30), and keeps the stress-test scenarios out of training entirely. Cross-validation uses `GroupKFold` with the scenario as the group. A test (`test_ml_evaluation.py`) asserts that the splits are disjoint.

The Isolation Forest is trained only on normal data from *training* scenarios (normal scenarios plus the pre-fault part of fault scenarios).

## 5. Anomaly detection

### 5.1 Statistical rolling z-score

For each service and each metric keep the last 20 normal values. For a new value x:

z = (x − mean) / std

The sample's anomaly score is the largest |z| over the six metrics and it is flagged when the score exceeds 3.5. Two details matter in practice: anomalous values are not added to the baseline (otherwise a ten-minute incident becomes the new normal), and the standard deviation has a floor (a near-constant metric would otherwise make tiny changes look huge).

### 5.2 Isolation Forest

Metrics are converted to per-service z-scores using means and standard deviations from normal training data, then a single 200-tree Isolation Forest is trained. The score is `-score_samples()` (higher = more anomalous); the threshold is the 99.5th percentile of training scores, so about 0.5% false alarms on normal data are expected by design.

## 6. Incident correlation

Anomalies of the configured detector are processed in time order and attached to an open group when they occur within 2 minutes of its latest anomaly and are linked by the same service, a direct dependency, a shared error trace, or a shared error-log signature (numbers and IDs removed). Groups with fewer than two anomalies are dropped. Severity: critical if any error rate ≥ 20% or ≥ 4 services; high if ≥ 5% or ≥ 3 services; medium if ≥ 2 services or ≥ 6 anomalies; otherwise low.

## 7. Root-cause ranking

### 7.1 Features (one row per service per incident)

| Feature | Meaning | Why it helps |
|---|---|---|
| cpu_dev, memory_dev, latency_dev, error_rate_dev, db_connections_dev | Peak deviation from the service's own pre-incident baseline, in (floored) standard deviations | The root usually shows the strongest *own* symptoms |
| request_drop_dev | Largest drop in requests | Crashes and upstream failures reduce traffic |
| anomaly_score | Highest Isolation Forest score in the incident | Overall abnormality |
| anomaly_count | Number of anomalous samples | Roots tend to be anomalous for longer |
| time_since_first_anomaly_s | Delay between the incident's first anomaly and this service's | Roots tend to fail first (not always) |
| num_downstream_failures | Failing services that depend on this one | A root explains other failures |
| anomalous_dependencies | Failing services that this one calls | If a dependency is failing, this service may be a victim |
| recent_deployment | Deployed within 15 minutes before or during | Changes cause incidents (but also happen randomly) |
| error_log_count | ERROR/CRITICAL log lines | Roots and victims both log errors, with different messages |

### 7.2 Model

`XGBClassifier` (250 trees, depth 3, learning rate 0.08, class re-weighting for 1 root vs 5 non-roots). For each incident the services are sorted by score. Per-prediction explanations use XGBoost's native SHAP-style contributions (`pred_contribs=True`).

### 7.3 Baselines

* **Random:** computed analytically: Top-1 = 1/6, Top-3 = 3/6, MRR = (1 + 1/2 + … + 1/6)/6.
* **Earliest anomaly:** the first anomalous service is the root (ties broken by score).
* **Highest anomaly score:** the most anomalous service is the root.

## 8. Results and interpretation

All numbers come from `python ml/evaluate.py` (`evaluation/results/results.md`).

### 8.1 E1 Anomaly detection (row level, test split, 88 scenarios)

| Method | Precision | Recall | F1 | Scenario detection rate | False-alarm samples/hour (normal) |
|---|---|---|---|---|---|
| Statistical z-score | 0.662 | 0.736 | 0.697 | 1.000 | 24.0 |
| Isolation Forest | 0.875 | 0.475 | 0.616 | 1.000 | 4.61 |

**Interpretation.** Neither method dominates. The statistical detector catches more affected samples (recall) and has the higher F1. Isolation Forest is more precise and raises about five times fewer false alarms on normal data. Both detected every injected fault at least once. Low recall is partly inherent: early samples of a slow memory leak and small traffic dips in callee services are labelled anomalous but are barely distinguishable from noise. "Median detection delay 0 s" means the first true anomalous sample was usually flagged in the same 30-second sample the fault began; the measurement resolution is one sample.

### 8.2 E2 Incident correlation

| Detector feeding correlation | Mean incidents per fault | Fragmented faults | Purity | Coverage | False incidents/hour (normal) |
|---|---|---|---|---|---|
| Statistical | 1.32 | 28.6% | 0.707 | 0.918 | 4.36 |
| Isolation Forest | 1.13 | 13.0% | 0.907 | 0.818 | 0.49 |

**Interpretation.** For an on-call engineer, false incidents are expensive. Isolation Forest input produces cleaner incidents (purity 0.91, fewer fragments) and about 9× fewer false incidents, at the cost of missing some affected services (coverage 0.82). This measured trade-off is why `DETECTION_METHOD=isolation_forest` is the default.

### 8.3 E3–E6 Root-cause ranking

| Method | Top-1 | Top-3 | MRR | 5-fold CV Top-1 | Stress Top-1 |
|---|---|---|---|---|---|
| Random (expected) | 0.167 | 0.500 | 0.408 | — | 0.167 |
| Earliest anomaly | 0.701 | 0.987 | 0.842 | 0.758 ± 0.065 | 0.452 |
| Highest anomaly score | 0.844 | 1.000 | 0.918 | 0.801 ± 0.074 | 0.583 |
| **XGBoost** | **0.948** | **1.000** | **0.974** | **0.972 ± 0.042** | **0.821** |

Test incidents with a concurrent distractor (21 of 77): XGBoost 0.809 vs earliest-anomaly 0.286 vs highest-score 0.667.

Leave-one-fault-type-out (E5): XGBoost Top-1 ranges from 0.778 (memory leak) and 0.861 (CPU spike) to 1.000; it is strongest exactly where single heuristics fail (dependency timeout: 0.972 vs 0.306/0.528).

Feature importance (share of gain): anomaly score 44%, anomaly count 16%, time since first anomaly 11%, anomalous dependencies 9%.

**Interpretation.**
1. Combining many weak clues beats any single clue. Each heuristic captures one idea ("first", "most anomalous"); XGBoost learns how they interact with graph position.
2. The advantage grows under stress: when an unrelated service misbehaves at the same time, "earliest" collapses (0.45) while XGBoost keeps 0.82 because a distractor has no failing dependents.
3. Generalisation to unseen fault types is good but imperfect; memory leaks are hardest because their onset is gradual, so the root does not look "first".
4. Top-3 is ~1.0 for all non-random methods: with six candidates, the real question is the ordering at the top, which is why Top-1 and MRR are the headline metrics.

### 8.4 Threats to validity

* **Synthetic data**: propagation follows the declared dependency graph exactly and the fault effects are hand-designed. Real systems have hidden dependencies (shared databases, hosts, networks), missing telemetry and correlated noise. Expect lower accuracy in production.
* **Same simulator for train and test**: different random seeds and scenarios, but the same generative model.
* **Small graph**: six services. Larger graphs mean more candidates and harder ranking.
* **Labels for "affected"** include mild effects that may be undetectable, which lowers measured recall.
* **Single run**: results depend on seed 2026; cross-validation gives a sense of variance (±0.04 Top-1).

## 9. Concepts explained from the basics

**Anomaly score.** A number saying how unusual a sample is. TRACE's z-score is "how many standard deviations from normal"; the Isolation Forest score is "how easily random cuts separate this point". Both need a threshold to turn a score into yes/no.

**Isolation Forest.** Imagine repeatedly drawing random lines to separate one point from all the others. A point in the middle of a crowd needs many lines; an odd point far away needs only a couple. Average that "number of cuts" over many random trees: few cuts means anomalous. It needs no labels, which is useful because real anomalies are rare and unlabelled.

**Feature engineering.** Turning raw data into numbers that make the pattern easy for a model to see. Raw latency (35 ms vs 210 ms) means different things per service; "latency is 8 standard deviations above *this service's* normal" is comparable across services.

**XGBoost.** Builds hundreds of small decision trees one after another; each new tree focuses on the mistakes of the trees before it (gradient boosting). The sum of all trees gives a score. It works very well on tables of numbers and can explain each prediction as a sum of feature contributions.

**Precision.** Of everything the detector flagged, what fraction was really anomalous? (Low precision = many false alarms.)

**Recall.** Of everything that was really anomalous, what fraction did the detector flag? (Low recall = missed problems.)

**F1-score.** The harmonic mean 2·P·R/(P+R): high only when both are high.

**Top-k accuracy.** The fraction of incidents where the true root cause is among the model's first k suggestions. Top-1 = "first guess right".

**Mean Reciprocal Rank (MRR).** Average of 1/(rank of the true root). Rank 1 → 1, rank 2 → 0.5, rank 3 → 0.33. Rewards being close to the top even when the first guess is wrong.

**Cross-validation.** Split the data into k groups; train on k−1 and test on the remaining one, k times. The mean and standard deviation show how stable the result is.

**Calibration.** A model is calibrated when a score of 0.8 means "right 80% of the time". XGBoost's raw outputs are not guaranteed to be calibrated, so TRACE calls them ranking scores.
