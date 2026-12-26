# Backend API Permanent Rules

- Use strict Pydantic v2 schemas for every request and response model.
- Return RFC 7807 problem details on 4xx/5xx responses; never leak stack traces.
- Every endpoint must have unit + integration test coverage and OpenAPI examples.
- Enforce pagination (`limit <= 100`, cursor-based) on all list endpoints.
