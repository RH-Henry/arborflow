---
name: api-security-audit
description: Audit API changes for injection risks, broken access control, rate limiting, and secret leaks
---

# API Security Audit Skill

## Procedure
1. Verify every route enforces authentication and object-level authorization (IDOR / BOLA checks).
2. Confirm all SQL queries use parameterized statements; reject raw string interpolation.
3. Check rate limiting, payload size caps, and timeout configurations on public and auth endpoints.
4. Scan diff for hardcoded secrets, overly broad CORS origins (`*` with credentials), or verbose error messages.
5. Verify sensitive state-changing actions emit immutable audit log entries.

## Verdict Format
Start with `PASS` or `FAIL`, followed by severity-ranked findings (`CRITICAL`, `HIGH`, `MEDIUM`) and exact file/line remediation steps.
