# Chapter 1: Introduction

## 1.1 Background
Most modern web applications are built as several cooperating services rather than one program: an authentication service, a product catalogue, inventory, payment, order orchestration and notifications, each deployed and scaled independently and communicating over the network. This architecture improves team autonomy and scalability, but it changes how failures look. A fault in one service rarely stays there: a slow payment service makes the order service wait, the order service's threads fill up, its error rate rises, and services it would have called receive less traffic. Operators observe these systems through three kinds of telemetry: **metrics** (numbers sampled over time), **logs** (text events) and **distributed traces** (the path of one request through many services) [11], [22].

## 1.2 Motivation
During an incident an engineer must answer: what happened, when did it start, which services are affected, what is the likely origin, what evidence supports it, has this happened before, and what should be checked next. Monitoring dashboards present the data but not the reasoning. The service with the loudest symptoms is frequently a victim rather than the cause, which makes manual diagnosis slow. AIOps, the application of machine learning to IT operations [1], [21], aims to automate parts of this work, and large language models (LLMs) now make it possible to explain findings in natural language [3], [4]. However, LLMs can produce confident but unsupported statements ("hallucinations") [16], which is unacceptable in incident response.

**[YOUR INPUT]** Add a personal motivation (an internship experience, a course project, or an outage you read about).

## 1.3 Problem statement
Given telemetry from a multi-service application, (i) detect abnormal behaviour, (ii) group related abnormalities into incidents, (iii) rank the services most likely to be the root cause of each incident, and (iv) produce an investigation report that explains these findings using retrieved operational knowledge, while ensuring that every claim is traceable to evidence and that the language model does not independently assert a root cause.

## 1.4 Objectives
1. Build a reproducible telemetry simulator with controlled fault injection and ground-truth labels.
2. Implement and compare a statistical and an Isolation Forest anomaly detector.
3. Implement an explainable incident correlation method.
4. Train an XGBoost root-cause ranking model and compare it with simple baselines using leakage-free evaluation.
5. Implement a retrieval-augmented investigation assistant with explicit grounding checks and a mock mode.
6. Deliver the system as a usable web application with automated tests and reproducible deployment.

## 1.5 Scope
In scope: six simulated services, seven fault types, metrics/logs/traces/deployments, one PostgreSQL database with pgvector, a single FastAPI application with a background worker, a React interface, hosted LLM/embedding APIs (optional).
Out of scope: production deployment at scale, Kubernetes, streaming infrastructure (e.g. Kafka), automatic remediation, graph neural networks, multi-agent LLM systems, and real company telemetry.

## 1.6 Contributions
* A fault-injection dataset of 372 scenarios with per-sample and per-incident ground truth, including concurrent unrelated degradations for robustness testing.
* An evaluation showing that an XGBoost ranker reaches Top-1 accuracy 0.948 on held-out incidents versus 0.844 for the best single-rule baseline, and 0.821 versus 0.583 when an unrelated service fails concurrently **[RESULTS: saved run]**.
* A RAG workflow in which a validator enforces citation of evidence and prevents the language model from overriding the ML ranking.

## 1.7 Organisation of the report
Chapter 2 reviews related work. Chapter 3 analyses requirements. Chapter 4 presents the design. Chapter 5 describes the implementation. Chapter 6 reports experiments and results. Chapter 7 concludes and outlines future work.
