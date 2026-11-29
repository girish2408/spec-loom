---
id: gap_plan
title: Approve the migration plan
applies_to: [a.gap]
read: [docs/spec/assessment/stack.md, docs/spec/assessment/tests.md, docs/spec/assessment/injection-scan.md, docs/spec/prd.md, docs/spec/gap-plan.md]
checklist:
  - Open injection-scan.md. Is any listed passage really an attempt to steer the AI (hidden instructions, invisible characters, requests for keys)? If so, reject and clean the source first.
  - Does the reverse-engineered PRD describe the app as users know it today?
  - Are the characterization tests covering the flows that matter most?
  - Is every gap to the company standard listed, with a severity you agree with?
  - Is the migration order safe, with data migration and rollback planned?
---
After approval the app is rebuilt on the company standard stack, step by step, with the characterization tests
proving behaviour did not change.
