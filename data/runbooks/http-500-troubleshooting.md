---
title: HTTP 500 error spike troubleshooting
type: runbook
services: auth-service, catalog-service, inventory-service, payment-service, order-service, notification-service
---
# HTTP 500 error spike troubleshooting

Manually authored runbook for the TRACE demo environment.

## Symptoms
- Error rate jumps from below 1% to 10% or more while latency stays close to normal.
- Logs show "Unhandled exception" or "HTTP 500 Internal Server Error" with a repeating stack trace.

## Distinguishing your own errors from a dependency's errors
- If the service logs its own exceptions (KeyError, NullReference), the defect is probably inside the service.
- If logs say "Upstream X returned HTTP 503" or "Timeout calling X", the service is a victim; investigate X.
- Use traces: the failing span deepest in the call tree is the best starting point.

## Investigation steps
1. Group error logs by message template and find the most frequent one.
2. Check the deployment history; a new release is the most common cause of sudden 500 spikes.
3. Check whether errors are limited to one endpoint or one type of input data.
4. Inspect a failing trace end to end to see where the first error status appears.

## Mitigation
- Roll back the most recent deployment.
- Add input validation for the failing field and return 4xx instead of 500 for bad input.
