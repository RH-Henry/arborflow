---
name: api-schema-design
description: Design versioned database migrations, Pydantic v2 models, and OpenAPI contracts
---

# API Schema Design Skill

## Procedure
1. Inspect existing models and migration history before proposing new columns or tables.
2. Design backward-compatible migrations (add nullable column -> backfill -> enforce NOT NULL in follow-up).
3. Define explicit Pydantic v2 request/response schemas with field constraints (`min_length`, `ge`, `le`), descriptions, and realistic JSON examples.
4. Add composite indexes for every query filter + sort pair expected in production traffic.
5. Document breaking changes, deprecation windows, and rollback SQL statements clearly.

## Checklist
- [ ] Primary keys, foreign keys, and `ON DELETE` behaviors are explicit.
- [ ] Timestamps use timezone-aware UTC (`TIMESTAMPTZ`).
- [ ] Soft-delete or audit columns match project conventions.
- [ ] OpenAPI schema validates without warnings.
