---
title: "Postmortem: e-mail provider slowness caused checkout timeouts"
type: postmortem
services: notification-service, order-service
---
# Postmortem: e-mail provider slowness caused checkout timeouts

Fictional historical incident written for the TRACE demo environment (not a real event).

## Summary
The external e-mail provider slowed down. notification-service requests took close to 3 seconds and order-service, which waited synchronously for the confirmation e-mail, timed out on checkout.

## Root cause
A dependency timeout: notification-service hung on the external provider, and its caller converted the slowness into errors.

## Lessons
- The service with the errors (order-service) was not the origin; the deepest slow span in the trace was.
- Send notifications asynchronously so checkout does not depend on them.
