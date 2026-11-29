# TRACE evaluation results

Generated 2026-11-28T21:39:36+00:00 by `python ml/evaluate.py`. All numbers come from running the models on the held-out test split of the synthetic TRACE dataset (seed 2026).

## E1 Anomaly detection (row level, test split)

| Method | Precision | Recall | F1 | Scenario detection rate | Median delay (s) | False-alarm rows/hour (normal) |
|---|---|---|---|---|---|---|
| Statistical z-score | 0.662 | 0.736 | 0.697 | 1.000 | 0.0 | 24.0 |
| Isolation Forest | 0.875 | 0.475 | 0.616 | 1.000 | 0.0 | 4.61 |

## E2 Incident correlation (test split)

| Detector feeding correlation | Faults matched | Mean incidents per fault | Fragmented | Root included | Coverage | Purity | False incidents/hour (normal) |
|---|---|---|---|---|---|---|---|
| Statistical z-score | 1.000 | 1.32 | 0.286 | 1.000 | 0.918 | 0.707 | 4.364 |
| Isolation Forest | 1.000 | 1.13 | 0.130 | 1.000 | 0.818 | 0.907 | 0.485 |

## E3 Root-cause ranking (test split, 77 incidents, 6 candidates each)

| Method | Top-1 | Top-3 | MRR |
|---|---|---|---|
| Random (analytical expectation) | 0.167 | 0.500 | 0.408 |
| Highest anomaly score | 0.844 | 1.000 | 0.918 |
| Earliest anomaly | 0.701 | 0.987 | 0.842 |
| XGBoost | 0.948 | 1.000 | 0.974 |

XGBoost as a binary classifier at threshold 0.5 (service level): precision 0.884, recall 0.987, F1 0.932.

## E4 5-fold cross-validation grouped by scenario (all fault scenarios)

| Method | Top-1 mean ± std | MRR mean ± std |
|---|---|---|
| Highest anomaly score | 0.801 ± 0.074 | 0.892 ± 0.039 |
| Earliest anomaly | 0.758 ± 0.065 | 0.872 ± 0.033 |
| XGBoost | 0.972 ± 0.042 | 0.986 ± 0.021 |

## E5 Leave-one-fault-type-out (Top-1)

| Held-out fault type | Highest score | Earliest anomaly | XGBoost |
|---|---|---|---|
| cpu_spike | 0.917 | 0.861 | 0.861 |
| db_connection_exhaustion | 1.000 | 0.750 | 0.972 |
| dependency_timeout | 0.306 | 0.528 | 0.972 |
| high_latency | 0.778 | 0.861 | 0.944 |
| http_500_spike | 0.750 | 0.861 | 1.000 |
| memory_spike | 0.861 | 0.583 | 0.778 |
| service_crash | 1.000 | 0.861 | 1.000 |

## E6 Stress test (84 incidents, every one with a strong concurrent unrelated degradation; model trained only on the standard training split)

| Method | Top-1 | Top-3 | MRR |
|---|---|---|---|
| Highest anomaly score | 0.583 | 1.000 | 0.780 |
| Earliest anomaly | 0.452 | 0.976 | 0.707 |
| XGBoost | 0.821 | 1.000 | 0.909 |

Standard test split broken down: 21 incidents contain a concurrent distractor.

| Method | Top-1 without distractor | Top-1 with distractor |
|---|---|---|
| Highest anomaly score | 0.911 | 0.667 |
| Earliest anomaly | 0.857 | 0.286 |
| XGBoost | 1.000 | 0.809 |

## Charts

![evaluation/charts/e1_detection_comparison.png](../../evaluation/charts/e1_detection_comparison.png)
![evaluation/charts/e1_recall_by_fault_type.png](../../evaluation/charts/e1_recall_by_fault_type.png)
![evaluation/charts/e3_rca_comparison.png](../../evaluation/charts/e3_rca_comparison.png)
![evaluation/charts/e3_top1_by_fault_type.png](../../evaluation/charts/e3_top1_by_fault_type.png)
![evaluation/charts/xgboost_feature_importance.png](../../evaluation/charts/xgboost_feature_importance.png)
![evaluation/charts/e5_leave_one_fault_type_out.png](../../evaluation/charts/e5_leave_one_fault_type_out.png)
![evaluation/charts/e6_stress_test.png](../../evaluation/charts/e6_stress_test.png)
![evaluation/charts/example_incident_timeline.png](../../evaluation/charts/example_incident_timeline.png)
