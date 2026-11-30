---
id: AD-reverse-prd
title: "Adopt: reverse-spec the PRD from code"
role: product-manager
reads: [docs/spec/assessment/stack.md, "the source app (read-only reference folder)"]
templates:
  docs/spec/prd.md: prd.md
required_sections:
  docs/spec/prd.md: ["## Features", "## User stories"]
done_when:
  - Describes what the app does today, not what it should do. Bugs found are listed as known issues, not fixed in the spec.
  - Every screen and route maps to a feature F.. and at least one story US-.. with acceptance criteria.
  - Each feature notes the source files that implement it.
exit_verification:
  - "test -s docs/spec/prd.md"
  - "grep -q '^## Features' docs/spec/prd.md"
---

## Purpose
The migration must keep the app's behaviour. This PRD is the record of that behaviour; the characterization tests
and the gap plan are both checked against it.

## Steps
1. Walk every route, screen and job. Group them into features.
2. For each feature write stories in the standard format `### US-01 (F01) As a … I can …`.
3. Write acceptance criteria from what the code actually does (including odd behaviour — mark it `as-is`).
4. List known issues separately; fixing them is a later change request.
