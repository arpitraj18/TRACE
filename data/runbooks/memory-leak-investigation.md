---
title: Memory leak and memory spike investigation
type: runbook
services: auth-service, catalog-service, inventory-service, payment-service, order-service, notification-service
---
# Memory leak and memory spike investigation

Manually authored runbook for the TRACE demo environment.

## Symptoms
- Memory usage climbs steadily over minutes instead of oscillating around a stable level.
- "Heap usage after full garbage collection" warnings, long GC pauses, and eventually OutOfMemoryError or OOMKilled restarts.
- Latency increases late in the leak because garbage collection consumes CPU time.

## Why memory leaks are hard to catch early
A leak grows slowly. Early samples look almost normal, so anomaly detectors often fire only once memory is far above baseline. Expect detection to lag behind the real start of the problem.

## Investigation steps
1. Plot memory for the last hour and check whether it grows linearly; note when growth began.
2. Correlate the start of growth with deployments, configuration changes or new traffic patterns.
3. Take two heap dumps a few minutes apart and compare which object types grew.
4. Look for unbounded caches, growing in-memory queues, or listeners that are registered but never removed.

## Mitigation
- Restart affected instances one by one to buy time (this does not fix the leak).
- Roll back the deployment that introduced the growth.
- Add a size limit or time-to-live to caches.
