---
id: CR-impact
title: "Change: impact analysis"
role: solution-architect
reads: [docs/spec/architecture.md, docs/spec/traceability.md, "the code", "the change request in the prompt"]
templates:
  "docs/spec/changes/{{change_id}}-impact.md": change-impact.md
required_sections:
  "docs/spec/changes/{{change_id}}-impact.md": ["## Affected lanes", "## Affected files", "## Tests to re-run", "## Risk"]
done_when:
  - Every lane, component, file and contract operation the change touches is listed.
  - The tests that must be re-run or updated are named, by file.
  - Data, security and performance impact are each stated, or explicitly "none".
  - A rollback plan exists if the change includes a migration.
exit_verification:
  - "test -s docs/spec/changes/{{change_id}}-impact.md"
  - "grep -q '^## Affected lanes' docs/spec/changes/{{change_id}}-impact.md"
---

## Purpose
Builders on a change only see their lane. Your impact list tells them where to look and tells the reviewer what to
re-check, so a small change does not break something far away.

## Steps
1. Use traceability.md to go from affected stories to code paths and tests.
2. Search the code for every use of the operations, tables and components that change.
3. Classify the risk (low / medium / high) and say why.
4. Name the regression tests that prove nothing else broke.
