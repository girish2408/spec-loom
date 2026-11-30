---
id: T19
title: Traceability, runbook + release notes
role: release-manager
reads: [docs/spec/prd.md, docs/spec/contracts/openapi.yaml, docs/spec/test-plan.md, docs/spec/reviews/, "deploy/*/outputs.json", docs/spec/assumptions.md]
templates:
  docs/spec/traceability.md: traceability.md
  docs/spec/release-notes.md: release-notes.md
  docs/spec/runbook.md: runbook.md
required_sections:
  docs/spec/traceability.md: ["## Traceability", "## Gaps"]
  docs/spec/release-notes.md: ["## What's new", "## Known issues"]
  docs/spec/runbook.md: ["## Environments", "## Deploy", "## Rollback", "## Incidents"]
done_when:
  - Every story maps to its code, its contract operations, its tests and its review verdict.
  - Gaps are listed honestly (stories partly done, assumptions still unconfirmed, accepted residual risks).
  - Release notes are written for a business reader, with the live URLs of every environment.
  - The runbook lets an on-call engineer who never saw the project deploy, roll back and handle an incident.
exit_verification:
  - "test -s 'docs/spec/traceability.md'"
  - "test -s 'docs/spec/release-notes.md'"
  - "test -s 'docs/spec/runbook.md'"
  - "grep -q '^## Traceability' 'docs/spec/traceability.md'"
  - "grep -q '^## What's new' 'docs/spec/release-notes.md'"
  - "grep -q '^## Environments' 'docs/spec/runbook.md'"
---

## Client format (overlay)
This client wants release notes in their format: a one-page executive summary first (what changed for users, in
plain language, English and Arabic), then the technical notes. Number releases as YYYY.MM.N.

## Purpose
This is the handover. The person who approved the idea reads the release notes; the operations team reads the
runbook; an auditor reads the traceability matrix. Nothing in them may be invented — everything comes from the
files the run produced.

## Read first
- prd.md, the contract, test-plan.md, the reviews, every deploy/<env>/outputs.json, assumptions.md, the threat
  model's residual risks.

## Steps
1. Traceability table: story | feature | operations (from `x-stories`) | code paths | tests | review verdict.
2. Gaps: anything not fully covered, every assumption still marked `needs confirmation`, every accepted risk.
3. Release notes: version, date, what's new per feature, live URLs per environment, known issues, how to give
   feedback.
4. Runbook: environments and URLs, how to deploy, how to roll back (the SpecLoom ops action and the manual
   commands), how to destroy, monitoring and alerts, common incidents and their fixes, contacts and owners.

## Common mistakes
- Marking a story as covered because a test file exists, without checking it says `Covers:` for that story.
- Release notes written as a commit log.
