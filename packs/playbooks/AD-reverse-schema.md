---
id: AD-reverse-schema
title: "Adopt: reverse-spec the data schema"
role: data-engineer
reads: ["the source app models, migrations and database config"]
done_when:
  - schema.sql reproduces the current tables, keys and constraints exactly.
  - Missing keys, indexes or constraints are listed as comments marked `-- GAP:`.
  - Sensitive columns are commented with their classification.
exit_verification:
  - "test -s docs/spec/contracts/schema.sql"
---

## Purpose
Data outlives code. The migration must move existing data without loss, so the target schema starts from an exact
copy of today's.

## Steps
1. Read ORM models, migrations and any raw SQL.
2. Write the current schema as PostgreSQL DDL (note type conversions if the source database differs).
3. Mark every gap with `-- GAP:` for the gap plan.
