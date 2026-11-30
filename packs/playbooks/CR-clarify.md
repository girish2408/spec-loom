---
id: CR-clarify
title: "Change · feature: clarify the request"
role: business-analyst
reads: [docs/spec/prd.md, docs/spec/brd.md, docs/spec/assumptions.md, "the change request in the prompt"]
templates:
  "docs/spec/changes/{{change_id}}-intake.md": change-intake.md
required_sections:
  "docs/spec/changes/{{change_id}}-intake.md": ["## Request", "## Why", "## Acceptance"]
done_when:
  - The request is restated with who asked, who benefits and the business reason.
  - New or changed stories are drafted with ids that continue the PRD numbering (never reuse an id).
  - Each story has Given / When / Then acceptance criteria.
  - Assumptions are numbered and appended, not hidden.
exit_verification:
  - "test -s docs/spec/changes/{{change_id}}-intake.md"
  - "grep -q '^## Request' docs/spec/changes/{{change_id}}-intake.md"
---

## Purpose
A change request on a live product must fit what already exists. You make it precise and connect it to the current
PRD so the delta (next task) can say exactly what changes.

## Steps
1. Read the current prd.md. Find the features the request touches.
2. Restate the request: what, who, why, and how we will know it worked.
3. Draft new stories (next free US- id) or list changed stories by id.
4. Write acceptance criteria, including what must keep working (regressions to avoid).
5. List assumptions and conflicts with existing behaviour.
