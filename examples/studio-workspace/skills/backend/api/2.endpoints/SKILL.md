---
name: api-endpoints
description: Implement FastAPI route handlers, dependency injection, pagination, and structured error handling
---

# API Endpoints Skill

## Procedure
1. Keep route handlers thin: validate input via Pydantic, delegate business logic to service modules, and map domain errors to RFC 7807 responses.
2. Use dependency injection (`Depends`) for database sessions, authentication, and feature flags.
3. Enforce cursor-based pagination on list endpoints with `limit` capped at 100.
4. Emit structured JSON logs with `request_id`, `user_id`, and latency metrics; never log PII or authorization headers.
5. Make write endpoints idempotent where retries can occur (`Idempotency-Key` header for POST mutations).

## Checklist
- [ ] Proper HTTP status codes (`201 Created`, `204 No Content`, `409 Conflict`, `422 Unprocessable Entity`).
- [ ] Async I/O is never blocked by synchronous CPU or network calls.
- [ ] All query parameters have explicit bounds and safe defaults.
