---
id: AD-characterize
title: "Adopt: characterization tests"
role: qa-lead
reads: [docs/spec/assessment/tests.md, "the source app"]
done_when:
  - Every main user flow from the assessment has a test that records today's behaviour.
  - Tests run against the migrated app as well (same inputs, same expected outputs).
  - Each test file says `Covers:` with the flow or story it locks.
exit_verification:
  - "test -n \"$(ls tests/characterization 2>/dev/null)\""
---

## Purpose
Characterization tests are the safety net for the migration: they say "this is what it does now", and the test
gate fails if the migrated app behaves differently.

## Steps
1. Pick the flows from tests.md marked untested, plus the most used flows.
2. Write black-box tests (HTTP or UI) that do not depend on internal code, so they survive the rewrite.
3. Record actual outputs as expected values, even odd ones — mark those `as-is`.
