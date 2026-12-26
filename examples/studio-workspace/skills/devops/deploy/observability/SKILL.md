---
name: devops-observability
description: Configure structured logging, OpenTelemetry traces, SLO alerts, and runbook links
---

# DevOps Observability Skill

## Guidelines
1. Instrument every service boundary (HTTP, DB, queue, external API) with OpenTelemetry spans.
2. Alert on symptoms (SLO burn rate, user-facing 5xx, latency p99), not noisy causes (CPU spikes).
3. Attach a concrete runbook link and rollback command to every paging alert.
4. Keep metric cardinality bounded (never put `user_id` or raw URL paths in Prometheus labels).
5. Redact tokens, passwords, and emails at the logging pipeline layer.
