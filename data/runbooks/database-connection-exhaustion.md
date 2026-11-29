---
title: Database connection pool exhaustion
type: runbook
services: payment-service, order-service, inventory-service, auth-service
---
# Database connection pool exhaustion

Manually authored runbook for the TRACE demo environment.

## Symptoms
- The service's active DB connections sit at the configured pool maximum (for example 50/50 on payment-service).
- Logs contain "Timeout acquiring DB connection from pool" or "connection pool exhausted".
- Latency rises sharply because requests wait for a free connection; error rate rises when waits time out.
- Callers (for example order-service calling payment-service) see slow responses and HTTP 503 errors a little later.

## Likely causes
- A slow query holds connections much longer than usual (missing index, lock contention, large table scan).
- A connection leak: code paths that do not return connections to the pool, often in error handlers.
- A traffic burst larger than the pool can serve.
- A recent deployment that changed the pool size, the query pattern or transaction scope.

## Investigation steps
1. Confirm saturation: compare db_connections with the pool maximum for the service and check when it first reached the limit.
2. Check whether request volume increased. If traffic is flat, saturation points to slow queries or leaks rather than load.
3. Inspect slow-query logs and the database's active sessions for long-running or idle-in-transaction connections.
4. Check deployments in the 30 minutes before the first anomaly; review changes to transactions and pool settings.
5. Verify that callers' errors start after the saturated service's errors (propagation), not before.

## Mitigation
- Terminate stuck idle-in-transaction sessions on the database.
- Temporarily raise the pool size only if the database has spare capacity; otherwise you move the bottleneck.
- Roll back a suspicious deployment.
- Add statement timeouts so one slow query cannot hold a connection indefinitely.

## Verification
Pool utilisation drops below 70%, the "acquiring connection" errors stop, and caller error rates return to baseline.
