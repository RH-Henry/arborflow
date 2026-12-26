---
name: api-tests
description: Write deterministic pytest unit and integration tests covering happy paths, edge cases, and auth errors
---

# API Testing Skill

## Procedure
1. Cover every new endpoint with at least: happy path, validation failure (`422`), unauthorized (`401`), forbidden (`403`), and not-found (`404`).
2. Use isolated database transactions or ephemeral test databases so tests run in any order and in parallel (`pytest -n auto`).
3. Freeze clocks and mock external HTTP calls; never rely on live third-party APIs in CI.
4. Assert exact response payloads and database side effects, not just HTTP status codes.
5. Verify pagination boundaries (empty list, exact page size, invalid cursor).

## Checklist
- [ ] Zero flaky sleeps or real network dependencies.
- [ ] Edge cases (Unicode, max lengths, concurrent writes) are exercised.
- [ ] Coverage on modified service and router modules >= 90%.
