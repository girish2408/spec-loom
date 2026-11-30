---
id: AD-gap-plan
title: "Adopt: gap plan vs the company standard"
role: solution-architect
reads: [docs/spec/assessment/stack.md, docs/spec/assessment/tests.md, docs/spec/prd.md, docs/spec/contracts/]
templates:
  docs/spec/gap-plan.md: gap-plan.md
required_sections:
  docs/spec/gap-plan.md: ["## Current vs target", "## Gaps", "## Migration plan", "## Risks"]
done_when:
  - A table compares current and target for every layer of the company standard stack.
  - Every gap has a severity, an owner lane and the migration step that closes it.
  - The plan is ordered so the app keeps working after each step, with the characterization tests as the check.
  - Data migration and cut-over are planned, including rollback.
exit_verification:
  - "test -s docs/spec/gap-plan.md"
  - "grep -q '^## Current vs target' docs/spec/gap-plan.md"
---

## Purpose
An architect approves this plan before any code changes. It is the contract for the migration: builders follow it,
and the certify gate scores the result against the Org Profile.

## Steps
1. Current vs target per layer (UI, API, data, auth, infra, CI, observability, tests).
2. Gaps from the assessment, the reverse specs (`GAP:` comments) and the guardrails.
3. Migration steps per lane, in a safe order.
4. Data migration and cut-over plan, with rollback.
5. Risks and what the characterization tests do not cover.
