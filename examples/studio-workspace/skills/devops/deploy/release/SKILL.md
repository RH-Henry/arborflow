---
name: devops-release
description: Build reproducible Docker images, run pre-deploy smoke checks, and execute staged rollouts
---

# DevOps Release Skill

## Procedure
1. Build multi-stage Docker images pinned to exact digest hashes; run containers as non-root user.
2. Verify database migrations are backward-compatible before rolling out new application replicas.
3. Run healthcheck (`/healthz`), readiness (`/readyz`), and synthetic smoke tests against staging.
4. Roll out progressively (canary 10% -> 50% -> 100%) while monitoring 5xx rate and p95 latency.
5. Prepare one-command rollback tag and document release notes in `CHANGELOG.md`.
