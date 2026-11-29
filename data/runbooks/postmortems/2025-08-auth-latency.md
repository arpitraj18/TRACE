---
title: "Postmortem: auth-service latency slowed checkout and payments"
type: postmortem
services: auth-service, payment-service, order-service
---
# Postmortem: auth-service latency slowed checkout and payments

Fictional historical incident written for the TRACE demo environment (not a real event).

## Summary
A configuration change raised the password-hashing cost factor on the token refresh path. auth-service CPU went above 90% and latency rose from about 35 ms to 400 ms. Because payment-service and order-service both call auth-service, both became slow.

## Root cause
CPU saturation in auth-service caused by the hashing cost change.

## Lessons
- When several services degrade together, look for a shared dependency they all call.
- CPU-bound regressions show up as CPU plus latency with flat request volume.
