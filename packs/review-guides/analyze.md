---
id: analyze
title: Approve the specification
applies_to: [a.analyze]
read: [docs/spec/intake.md, docs/spec/assumptions.md, docs/spec/brd.md, docs/spec/nfr.md, docs/spec/prd.md, docs/spec/architecture.md, docs/spec/threat-model.md, docs/spec/infra-plan.md]
checklist:
  - Is the problem and every goal what the requester actually meant?
  - Read every assumption marked "needs confirmation". Correct any that are wrong in your comment.
  - Are the features and their priorities right? Is anything missing or out of scope that should be in?
  - Does every user story have acceptance criteria you would accept in a demo?
  - Are the NFR numbers (latency, uptime, users) realistic for the business?
  - Does the architecture stay inside the company stack and guardrails? Are the ADRs convincing?
  - Is the infra cost estimate acceptable?
  - Are the threat model's residual risks acceptable to you?
---
This is the most valuable review in the whole run: fixing a mistake here costs one loop; fixing it after the build
costs many. If something is wrong, choose **Request changes** and say exactly what to change — the tasks that wrote
these files run again with your comment.
