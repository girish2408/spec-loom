---
id: T03
title: Features + user stories
role: business-analyst
reads: [docs/spec/intake.md, docs/spec/brd.md, docs/spec/nfr.md, docs/spec/assumptions.md]
templates:
  docs/spec/prd.md: prd.md
required_sections:
  docs/spec/prd.md: ["## Features", "## User stories", "## Story map", "## Out of scope"]
done_when:
  - 'Every feature has an id and heading `### F01: <name>`, a description and a priority (Must / Should / Could).'
  - Every feature is referenced by at least one story heading `### US-01 (F01) As a <role> I can …`.
  - Every story has `Acceptance criteria:` in Given / When / Then form, including at least one failure case.
  - Story ids are unique and never reused; they will be quoted by tests (T16) and traceability (T19).
  - The Story map table has one row per story with its feature, the stories it depends on (or —) and the data objects it reads or writes; SpecLoom builds one task per story from it, so a missing row means a story is not built.
exit_verification:
  - "test -s docs/spec/prd.md"
  - "grep -q '^## Features' docs/spec/prd.md"
---

## Purpose
The PRD is the contract between business and engineering. The task checks read it by id: every feature needs a
story, every story needs acceptance criteria, and later every story needs an end-to-end test. The ids you choose
here are used all the way to the release notes.

## Read first
- intake.md (scope), brd.md (objectives), nfr.md (quality numbers), assumptions.md.

## Steps
1. List the features under `## Features` in priority order. For each: what it does, who uses it, Must/Should/Could,
   and which BRD objective it serves.
2. Under `## User stories`, write 1–5 stories per feature. Format the heading exactly
   `### US-07 (F03) As a shop owner I can confirm an order`.
3. Under each story write `Acceptance criteria:` with Given / When / Then lines. Cover the happy path, one
   validation error and one permission case (who must NOT be able to do it).
4. Add `## Data` listing the main business objects and their key fields (T09 turns this into a schema).
5. Add `## Out of scope` (copy from intake.md, plus anything you cut).

## Common mistakes
- Stories that describe the UI ("click the blue button"). Describe the outcome.
- One giant story per feature. If it cannot be tested in one end-to-end test, split it.
- Acceptance criteria without the failure case.
