---
title: "Postmortem: inventory-service crash loop after OOMKilled"
type: postmortem
services: inventory-service, catalog-service, order-service
---
# Postmortem: inventory-service crash loop after OOMKilled

Fictional historical incident written for the TRACE demo environment (not a real event).

## Summary
inventory-service entered a crash loop (exit code 137) after a bulk stock import loaded an entire supplier file into memory. Product pages and checkout both failed because catalog-service and order-service call inventory-service.

## Root cause
Unbounded memory use during bulk import, followed by repeated OOMKilled restarts.

## Lessons
- A crashed service shows LOW CPU and near-zero traffic; the high error rates appear in its callers.
- Stream large imports instead of loading them fully into memory.
