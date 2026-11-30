---
id: T09
title: Data schema + migrations plan
role: data-engineer
reads: [docs/spec/prd.md, docs/spec/architecture.md, docs/spec/nfr.md, docs/spec/threat-model.md]
done_when:
  - schema.sql runs on PostgreSQL without errors, from an empty database.
  - Every table has a primary key, created_at and updated_at; every foreign key has an index.
  - Constraints (NOT NULL, UNIQUE, CHECK, enums) enforce the business rules from prd.md, not only the API.
  - Personal or restricted data columns are commented with their classification from the threat model.
  - A comment block at the top explains the migration approach and seed data.
exit_verification:
  - "test -s docs/spec/contracts/schema.sql"
  - "grep -qi 'create table' docs/spec/contracts/schema.sql"
---

## Purpose
The schema is frozen with the API contract. Backend builders write migrations from it; a wrong key or missing index
here is expensive to fix once data exists.

## Read first
- prd.md `## Data`, the architecture's data flow, nfr.md (data size, retention), threat-model.md (classification).

## Steps
1. One table per business object; use UUID primary keys unless the stack pack says otherwise.
2. Relationships with foreign keys and `ON DELETE` behaviour chosen on purpose.
3. Indexes for every foreign key and every query the stories imply (lists, lookups by email, status filters).
4. Constraints for rules like "quantity > 0" or "status in (…)".
5. Audit: who created or changed a row, where the threat model requires it.
6. Retention: note which tables need deletion or anonymisation and after how long.
7. `COMMENT ON COLUMN` for sensitive columns.

## Common mistakes
- Storing money as float. Use numeric(12,2) or integer minor units.
- Storing passwords at all. The identity provider or a hash column only.
- No index on the foreign key used by every list screen.
