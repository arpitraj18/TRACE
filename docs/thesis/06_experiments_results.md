# Chapter 6: Experimental Setup and Results

**[RESULTS: saved run]** All numbers are from `evaluation/results/results.md`, generated 2026-11-28 by `python ml/evaluate.py` with dataset seed 2026. Charts are in `evaluation/charts/`.

## 6.1 Dataset
| Item | Value |
|---|---|
| Scenarios | 372: 336 fault, 36 normal |
| Fault types × services × repeats | 7 × 6 × 6 (+2 stress repeats) |
| Sample interval / scenario length | 30 s / 90 samples (45 min) |
| Metric rows / logs / spans | 200,880 / 211,835 / 334,800 |
| Ground-truth anomalous rows | 7.57% |
| Scenarios with a concurrent distractor | 153 |

## 6.2 Methodology
* **Split:** by scenario, stratified by fault type: 200 train, 88 test; 84 stress-test scenarios used only for evaluation. Splitting by row would leak information because samples of one incident are highly correlated.
* **Detector training:** Isolation Forest on normal data from training scenarios only.
* **RCA training:** features from incidents detected by the real pipeline on training scenarios (175 incidents, 1,050 rows).
* **Matching:** a detected incident matches a fault if it overlaps the fault window (plus 90 s for propagation).
* **Metrics:** detection: row-level precision, recall, F1, scenario detection rate, false alarms per hour on normal data. Correlation: incidents per fault, fragmentation, purity, coverage, false incidents per hour. RCA: Top-1, Top-3, MRR; XGBoost also as a classifier at 0.5.
* **Baselines:** random (analytical), earliest anomaly, highest anomaly score.

## 6.3 Experiments
| ID | Question | Data |
|---|---|---|
| E1 | Which detector better identifies affected samples? | Test split |
| E2 | Which detector produces better incidents? | Test split |
| E3 | Does XGBoost rank root causes better than baselines? | Test split (77 incidents) |
| E4 | How stable is that result? | 5-fold GroupKFold on train+test |
| E5 | Does it generalise to unseen fault types? | Leave-one-fault-type-out |
| E6 | Is it robust to a concurrent unrelated failure? | 84 stress scenarios |

## 6.4 Results
**E1 Anomaly detection**
| Method | Precision | Recall | F1 | Detection rate | False alarms/hour |
|---|---|---|---|---|---|
| Statistical z-score | 0.662 | 0.736 | 0.697 | 1.000 | 24.0 |
| Isolation Forest | 0.875 | 0.475 | 0.616 | 1.000 | 4.61 |

**E2 Correlation**
| Input | Incidents/fault | Fragmented | Purity | Coverage | False incidents/hour |
|---|---|---|---|---|---|
| Statistical | 1.32 | 0.286 | 0.707 | 0.918 | 4.364 |
| Isolation Forest | 1.13 | 0.130 | 0.907 | 0.818 | 0.485 |

**E3 Root-cause ranking (77 incidents, 6 candidates)**
| Method | Top-1 | Top-3 | MRR |
|---|---|---|---|
| Random (expected) | 0.167 | 0.500 | 0.408 |
| Earliest anomaly | 0.701 | 0.987 | 0.842 |
| Highest anomaly score | 0.844 | 1.000 | 0.918 |
| XGBoost | 0.948 | 1.000 | 0.974 |

XGBoost as a service-level classifier (threshold 0.5): precision 0.884, recall 0.987, F1 0.932.

**E4 Cross-validation (Top-1, mean ± std):** XGBoost 0.972 ± 0.042; highest score 0.801 ± 0.074; earliest anomaly 0.758 ± 0.065.

**E5 Leave-one-fault-type-out (Top-1)**
| Held-out type | Highest score | Earliest | XGBoost |
|---|---|---|---|
| cpu_spike | 0.917 | 0.861 | 0.861 |
| db_connection_exhaustion | 1.000 | 0.750 | 0.972 |
| dependency_timeout | 0.306 | 0.528 | 0.972 |
| high_latency | 0.778 | 0.861 | 0.944 |
| http_500_spike | 0.750 | 0.861 | 1.000 |
| memory_spike | 0.861 | 0.583 | 0.778 |
| service_crash | 1.000 | 0.861 | 1.000 |

**E6 Stress test (84 incidents, Top-1 / MRR):** XGBoost 0.821 / 0.909; highest score 0.583 / 0.780; earliest anomaly 0.452 / 0.707. Within the standard test split, the 21 incidents with a distractor: XGBoost 0.809, highest score 0.667, earliest 0.286.

**Feature importance (gain share):** anomaly score 0.443, anomaly count 0.158, time since first anomaly 0.115, anomalous dependencies 0.087.

Figures to include: `e1_detection_comparison.png`, `e3_rca_comparison.png`, `e3_top1_by_fault_type.png`, `e5_leave_one_fault_type_out.png`, `e6_stress_test.png`, `xgboost_feature_importance.png`, `example_incident_timeline.png`.

## 6.5 Discussion
1. **Detection is a trade-off, not a winner.** The statistical detector finds more affected samples; Isolation Forest is more precise and produces about 9× fewer false incidents. For incident creation, precision matters more because each false incident costs engineer attention, so TRACE uses Isolation Forest there.
2. **Combining signals beats single heuristics.** XGBoost improves Top-1 by 10.4 percentage points over the best baseline on the test split, and by 23.8 points under stress, where "earliest anomaly" collapses because the distractor often misbehaves first.
3. **Generalisation is good but uneven.** Unseen memory leaks (0.778) and CPU spikes (0.861) are hardest: gradual onset and weak propagation make the root look less distinctive.
4. **A lesson about evaluation.** An earlier simulator version produced 100% Top-1 for XGBoost and 94% for the earliest-anomaly rule. Investigating this perfect score revealed an unrealistically clean simulator rather than a strong model; adding same-sample propagation, gradual onset and concurrent failures produced the more credible results above.

## 6.6 Threats to validity
Synthetic data from one generative model; propagation only along the declared graph; six services; one seed for the main split (variance estimated by CV); mild-effect labels lower measured recall. Accuracy on real systems is expected to be lower. **[YOUR INPUT]** If time allows, add an experiment on a public dataset (e.g. LogHub logs for log anomaly detection) or with real embeddings for retrieval quality.

## 6.7 Qualitative evaluation of the assistant
**[YOUR INPUT]** Not measured automatically. Suggested protocol: generate reports for 10 incidents with a real LLM; ask 3 classmates to rate correctness, usefulness and clarity (1–5) and count unsupported statements; report validator warnings per report. Record whether mock mode or a real LLM was used.
