---
title: Notification service troubleshooting guide
type: runbook
services: notification-service, order-service
---
# Notification service troubleshooting guide

Manually authored runbook for the TRACE demo environment.

## Service overview
notification-service sends order-confirmation e-mails and push notifications. order-service calls it at the end of checkout. It has no downstream dependencies inside TRACE.

## Interpreting its metrics
- A drop in notification request count often means order-service is failing before it reaches the notification step; check order-service and its other dependencies first.
- If notification-service itself is slow, checkout latency increases because order-service waits for it.

## Steps
1. Check whether the traffic drop coincides with order-service errors.
2. Check the e-mail provider's status if notification latency increased.
3. Consider making notifications asynchronous so checkout does not wait for them.
