---
title: "Postmortem: checkout failures caused by payment database pool exhaustion"
type: postmortem
services: payment-service, order-service
---
# Postmortem: checkout failures caused by payment database pool exhaustion

Fictional historical incident written for the TRACE demo environment (not a real event).

## Summary
For 14 minutes checkout requests failed for about 9% of customers. payment-service exhausted its 50-connection database pool after a release that wrapped the fraud-check call inside a database transaction.

## Detection
Latency alerts fired on order-service first because it has the most traffic; engineers initially investigated order-service.

## Root cause
The release held a database connection while waiting on an external fraud-check API. When the fraud API slowed down, connections were held for seconds and the pool saturated.

## Lessons
- The loudest service (order-service) was a victim. Checking payment-service db_connections first would have shortened the investigation.
- Do not hold database transactions across external network calls.

## Actions taken
Rolled back the release, added a statement timeout, and moved the fraud check outside the transaction.
