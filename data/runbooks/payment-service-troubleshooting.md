---
title: Payment service troubleshooting guide
type: runbook
services: payment-service, order-service, auth-service
---
# Payment service troubleshooting guide

Manually authored runbook for the TRACE demo environment.

## Service overview
payment-service authorises and captures card payments through an external payment gateway. It calls auth-service to validate sessions and is called by order-service during checkout. It keeps a connection pool of 50 connections to its database.

## Normal behaviour
About 120 ms latency, error rate below 1%, roughly 20 active DB connections.

## Common failure modes
- Database connection pool exhaustion during traffic bursts or after deployments that lengthen transactions. See the database connection exhaustion runbook.
- Payment gateway slowness, which appears as high payment-service latency and timeouts in order-service.
- auth-service degradation, which makes payment-service slow and makes it look like the cause although it is a victim.

## First five minutes
1. Check payment-service db_connections against the pool maximum of 50.
2. Check whether auth-service is anomalous; if so, investigate auth-service first.
3. Check order-service: checkout failures confirm customer impact.
4. Check recent payment-service deployments.
