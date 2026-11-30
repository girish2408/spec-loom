---
id: AD-coverage
title: "Adopt: measure existing tests"
role: qa-lead
reads: ["the source app (read-only reference folder)"]
required_sections:
  docs/spec/assessment/tests.md: ["## Existing tests", "## Coverage", "## Untested areas"]
done_when:
  - Every existing test suite is listed with its tool, location and how to run it.
  - Coverage is measured where possible, otherwise estimated per component with the method stated.
  - The most important untested user flows are named; the characterization task will cover them.
exit_verification:
  - "test -s docs/spec/assessment/tests.md"
  - "grep -q '^## Existing tests' docs/spec/assessment/tests.md"
---

## Purpose
Before migrating anything we need to know what is protected by tests today. Untested flows are where a migration
silently changes behaviour.

## Steps
1. Find test folders, test configs and CI test steps.
2. Try to run the suites; record what passes, fails or cannot run.
3. Estimate coverage per component and list the user flows with no test.
