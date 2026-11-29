---
title: Service crash and recovery procedure
type: runbook
services: auth-service, catalog-service, inventory-service, payment-service, order-service, notification-service
---
# Service crash and recovery procedure

Manually authored runbook for the TRACE demo environment.

## Symptoms
- The service's request count drops close to zero and CPU and memory fall sharply.
- Logs show "Process exited with code 137 (OOMKilled)", failed health checks, or CrashLoopBackOff.
- Every caller logs "Connection refused" and opens its circuit breaker; services the crashed service would normally call receive less traffic.

## Investigation steps
1. Confirm the crash from the service's own logs (exit code, OOMKilled) rather than from callers' errors.
2. Check memory just before the crash; exit code 137 usually means the container hit its memory limit.
3. Check the last deployment and configuration change.
4. Check whether the crash loop is triggered by specific input (a "poison" message or request).

## Recovery
1. Roll back to the last known-good version if a deployment preceded the crash.
2. If out of memory, temporarily raise the memory limit and open a memory-leak investigation.
3. Verify recovery: request count returns to baseline and callers' circuit breakers close.
