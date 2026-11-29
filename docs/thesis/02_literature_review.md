# Chapter 2: Literature Review

> **[YOUR INPUT]** This chapter outlines what to cover and how TRACE relates to it. Read each cited work yourself, summarise it in your own words, and add papers you find. Do not cite a paper you have not read.

## 2.1 AIOps
AIOps applies machine learning and data analytics to IT operations. Notaro et al. [1] survey AIOps methods for failure management and organise contributions by when they intervene (for example failure prevention, prediction, detection, root-cause analysis and remediation). Dang et al. [21] discuss practical challenges of deploying AIOps in industry. A recent survey by Zhang et al. [4] reviews how LLMs are being used across these failure-management tasks. TRACE covers the detection, root-cause analysis and (assistive) remediation-guidance parts of this pipeline.

## 2.2 Anomaly detection in software systems
Chandola et al. [8] provide the classic taxonomy of anomaly detection (point, contextual and collective anomalies; statistical, classification-based and nearest-neighbour methods). Statistical baselines such as z-scores remain common in monitoring because they are simple and interpretable. Isolation Forest [5] detects anomalies by how easily random partitions isolate a point and needs no labels. For logs, deep-learning approaches such as DeepLog [9] model normal log sequences; LogHub [10] provides public log datasets for such research. TRACE compares a rolling z-score detector with Isolation Forest on multivariate service metrics.

## 2.3 Root-cause analysis in microservices
Soldani and Brogi [2] survey anomaly detection and root-cause analysis for multi-service applications, distinguishing log-, trace- and metric-based techniques and noting that many methods use the service dependency graph. Graph-based methods such as MicroRCA [20] localise root causes by analysing anomalous parts of the service graph. Distributed tracing, popularised by Google's Dapper [11] and standardised by OpenTelemetry [22], provides the request paths these methods rely on. TRACE uses a lighter approach: graph-aware features (failing dependents, failing dependencies) inside a supervised ranker trained on injected faults.

## 2.4 Machine learning for incident detection and ranking
Gradient-boosted trees, in particular XGBoost [6], are strong on tabular data and support per-prediction explanations using SHAP values [12]. Model scores from boosted trees are not necessarily calibrated probabilities [19], which motivates TRACE's choice to present them as ranking scores. Ranking quality is typically measured with Top-k accuracy and Mean Reciprocal Rank.

## 2.5 Retrieval-augmented generation
Lewis et al. [7] introduced retrieval-augmented generation, combining a retriever over a document collection with a generator. Gao et al. [15] survey RAG techniques including chunking, hybrid retrieval and re-ranking. Approximate nearest-neighbour indexes such as HNSW [14] make vector search fast (pgvector [23] implements HNSW inside PostgreSQL). Reciprocal Rank Fusion [13] is a simple, effective way to combine rankings from different retrieval methods. Hallucination in generated text is surveyed by Ji et al. [16].

## 2.6 Generative AI in software operations
Ahmed et al. [3] studied LLMs for recommending root causes and mitigation steps for cloud incidents, evaluating models on a large set of real incidents and with incident owners. **[YOUR INPUT]** Summarise their findings in your own words after reading the paper, and contrast them with TRACE: TRACE does not let the LLM choose the root cause; the ML ranking is authoritative and the LLM explains it with cited evidence.

## 2.7 Research gap and positioning
**[YOUR INPUT]** Suggested argument: existing work tends to address detection, RCA or LLM assistance separately, and LLM-based assistants are often evaluated without explicit safeguards against unsupported claims. TRACE contributes an end-to-end, reproducible, small-scale system in which (i) ML and GenAI responsibilities are separated, (ii) every generated statement is categorised and linked to evidence, and (iii) the ranker is evaluated against baselines under concurrent-failure stress. Be careful to phrase this modestly: TRACE is a student-scale prototype on synthetic data.
