---
title: Dependency timeout troubleshooting
type: runbook
services: order-service, payment-service, catalog-service, auth-service, inventory-service
---
# Dependency timeout troubleshooting

Manually authored runbook for the TRACE demo environment.

## Symptoms
- Callers log "Timeout after 3000 ms calling <service>" and retries.
- The called service's latency approaches the callers' timeout (about 3 seconds) while its own error rate rises only modestly.
- Thread pools in the called service fill up ("all workers busy").

## Key insight
The service with the most errors is often NOT the root cause. Callers convert slowness into errors when their timeouts fire. Follow the call graph downwards: the deepest service with abnormal latency is usually the origin.

## Investigation steps
1. From a failing trace, find which child span consumed most of the time.
2. Check that service's latency, thread-pool usage and its own downstream calls (database, external gateway).
3. Check whether the slow service depends on something external (payment gateway, e-mail provider) that is degraded.
4. Look for retry storms: retries multiply load on an already slow service.

## Mitigation
- Enable or tighten circuit breakers in callers so they fail fast.
- Reduce retry counts and add jittered backoff.
- Scale or restart the slow service if it is stuck; fail over the external dependency if possible.
