---
title: High request latency investigation
type: runbook
services: auth-service, catalog-service, inventory-service, payment-service, order-service, notification-service
---
# High request latency investigation

Manually authored runbook for the TRACE demo environment.

## Symptoms
- p95 latency above the 500 ms SLO; "Slow request" and "Slow query detected" warnings.
- Error rate initially normal; errors appear only when callers start timing out.

## Investigation steps
1. Decide whether latency is the service's own or inherited: compare its latency with the latency of the services it calls.
2. If it is the service's own latency, look at slow-query logs, lock waits and CPU.
3. Check recent deployments and configuration changes (new query, removed cache, changed index).
4. Check whether only a subset of endpoints is slow.

## Mitigation
- Roll back the change that introduced the slow path.
- Add the missing index or cache.
- Shed non-critical load (for example, delay notifications) to protect checkout latency.
