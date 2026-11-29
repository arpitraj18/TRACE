---
title: High CPU usage investigation
type: runbook
services: auth-service, catalog-service, inventory-service, payment-service, order-service, notification-service
---
# High CPU usage investigation

Manually authored runbook for the TRACE demo environment.

## Symptoms
- CPU usage near the container limit (above 90%), often with "CPU throttling detected" warnings.
- Request queue depth grows; latency rises gradually, then errors appear as worker pools saturate.

## Common causes
- A hot loop or an inefficient algorithm introduced by a code change.
- Expensive work triggered per request (regular expressions, serialisation of large payloads, password hashing with high cost factors).
- Garbage-collection pressure caused by memory growth (check memory at the same time).
- A legitimate traffic increase with insufficient replicas.

## Investigation steps
1. Check whether request count rose at the same time. CPU rising with flat traffic suggests a code or data problem.
2. Compare memory usage: CPU plus steadily growing memory often means garbage-collection thrashing (see the memory leak runbook).
3. Capture a CPU profile or thread dump from one instance and look for the hottest functions.
4. Check deployments shortly before the spike.
5. Check whether only one service is affected; if several unrelated services spike together, suspect the host or a shared dependency.

## Mitigation
- Scale out horizontally if the cause is load.
- Roll back the latest deployment if the spike started right after it.
- Disable the expensive feature behind a feature flag where possible.
