---
id: AD-reverse-api
title: "Adopt: reverse-spec the API contract"
role: api-engineer
reads: [docs/spec/assessment/stack.md, "the source app routes and handlers"]
done_when:
  - Every existing route appears in openapi.yaml with its real request and response shapes.
  - 'Routes without authentication are marked `security: []` and listed as a finding in the description.'
  - The contract is valid OpenAPI 3.1 and includes a `/health` operation (added if the app had none).
exit_verification:
  - "test -s docs/spec/contracts/openapi.yaml"
---

## Purpose
Once frozen, this contract is what the migrated backend must keep serving, so existing clients do not break.

## Steps
1. List routes from the router, controllers or serverless functions.
2. Derive schemas from validation code, models and real responses.
3. Mark inconsistencies (different error shapes, no pagination) in `description` — the gap plan decides whether to
   standardise them.
