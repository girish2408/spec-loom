---
id: T08
title: API contract (OpenAPI 3.1)
role: api-engineer
reads: [docs/spec/prd.md, docs/spec/architecture.md, docs/spec/threat-model.md, docs/spec/nfr.md]
done_when:
  - Valid OpenAPI 3.1 that parses without errors.
  - 'Every user story is served by at least one operation; each operation has `x-stories: [US-..]`.'
  - 'Every operation has an operationId, a security requirement (or explicit `security: []`), request and response schemas, and 4xx error responses.'
  - One shared Error schema; pagination, filtering and sorting follow a single convention.
  - A `/health` operation exists (the live-health gate calls it).
exit_verification:
  - "test -s docs/spec/contracts/openapi.yaml"
  - "grep -qE '^openapi: *[\"'\\'']?3\\.' docs/spec/contracts/openapi.yaml"
---

## Purpose
After the freeze gate this contract is law: backend implements it, web and mobile call it, contract tests check the
live API against it. Every gap here becomes a mismatch between lanes later.

## Read first
- prd.md (stories and data), architecture.md (components and auth), threat-model.md (mitigations such as rate
  limits and authorisation rules).

## Steps
1. `info`: title, version 1.0.0, description. `servers`: `/api`.
2. `components.securitySchemes` from the architecture (bearer JWT or the company SSO).
3. `components.schemas`: one schema per business object from prd.md `## Data`, with required fields, formats,
   max lengths and enums. Separate `<Thing>Create` and `<Thing>Update` where fields differ.
4. Paths grouped by tag per feature. For every story: the operations it needs, with `x-stories`.
5. Responses: 200/201 with schemas, 400 validation, 401, 403, 404, 409 where it applies, 429 if rate-limited. All
   errors use the shared Error schema `{code, message, details}`.
6. Lists: `?page`, `?page_size` (max 100), returning `{items, total, page, page_size}`.
7. Add realistic `examples` on the main operations; contract tests use them.

## Common mistakes
- Operations without error responses: contract tests then fail on every 4xx.
- Different list shapes per endpoint.
- Leaving auth for "later". Security is part of the contract.
