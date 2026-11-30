---
id: build
title: Build a lane for a group of features (T12 backend, T13 web, T14 mobile)
role: "{{lane}}-engineer"
reads: [docs/spec/prd.md, docs/spec/architecture.md, docs/spec/contracts/, docs/spec/threat-model.md, docs/spec/ux.md, docs/spec/nfr.md]
done_when:
  - "Every story of the features in scope ({{scope}}) works in the {{lane}} lane and meets its acceptance criteria."
  - Code calls or implements the frozen contracts exactly — no new endpoints, fields or tables.
  - Unit tests cover the business rules; contract tests prove requests and responses match the OpenAPI file.
  - The lane's lint and test commands from the stack pack pass.
  - Mitigations from the threat model that belong to this lane are implemented and tested.
  - No secrets, no TODO stubs left in code paths a story uses.
  - New dependencies are maintained, pinned in the lockfile and free of known high/critical vulnerabilities (the security gate runs OSV-Scanner, Trivy, Semgrep, Bandit and gitleaks on your lane).
exit_verification:
  - "! git grep -nE '^(<<<<<<<|>>>>>>>)( |$)' -- ."
---

## Purpose
You are one of several builders working at the same time, each in its own lane and its own working copy. You only
see your owned paths change; the contracts are how you stay in line with the others.

## Read first
- prd.md stories for the features in scope, the contracts in docs/spec/contracts/, architecture.md (your lane's
  components), threat-model.md mitigations for your lane, ux.md and design-tokens.json for UI lanes.

## Steps
1. List the stories in scope and their acceptance criteria. That list is your to-do list.
2. Follow the stack pack's folder layout and conventions for the {{lane}} lane.
3. Backend: implement operations from the OpenAPI file, migrations from schema.sql, validation, authorisation per
   role, structured logs, `/health`. Web and mobile: screens and states from ux.md, tokens from
   design-tokens.json, API calls generated from or typed against the contract.
4. Write tests as you go: unit tests for rules, contract tests for every operation you implement or call, a
   test for each threat-model mitigation in your lane.
5. Run the lane's lint and test commands until they pass.
6. Update `.env.example` with any new variable (placeholder values only).

## When the contract seems wrong
Do not change it. Implement against it, and write the problem in docs/spec/assumptions.md if you own it, or in
your summary otherwise, so the reviewer can raise a change request.

## Common mistakes
- Adding an endpoint "the frontend will need". If it is not in the contract, it does not exist.
- Mocking the thing under test so the test always passes.
- Touching files outside your owned paths: they are discarded.
