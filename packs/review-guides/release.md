---
id: release
title: Approve the release
applies_to: [a.release]
read: [docs/spec/test-plan.md, docs/spec/reviews/, docs/spec/threat-model.md, docs/spec/infra-plan.md]
checklist:
  - Did the traceability, test-suite and security gates all pass?
  - Does every user story have an end-to-end test (coverage matrix in test-plan.md)?
  - Are the security scan findings and residual risks acceptable?
  - Is the infra cost estimate for the first environment approved by the budget owner?
  - Is it the right time to deploy (no freeze window, stakeholders informed)?
---
Approving starts real deployment to the first environment on the target cloud. That creates resources and cost.
