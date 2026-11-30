---
id: AD-evidence
title: "Adopt: evidence pack and handover"
role: tech-writer
reads: [docs/spec/gap-plan.md, docs/spec/prd.md, "deploy/*/outputs.json", "gate results in the prompt"]
templates:
  docs/spec/runbook.md: runbook.md
done_when:
  - README.md explains what the app is, how to run it locally and where it is deployed.
  - The runbook covers deploy, rollback, destroy and incidents.
  - The evidence summary lists every gap from the gap plan with how it was closed and the gate that proves it.
exit_verification:
  - "test -s docs/spec/runbook.md"
---

## Purpose
The adopted app now belongs to the company. Operations and audit teams need to run it and trust it without asking
the people who built it.

## Steps
1. Rewrite README.md for a new engineer.
2. Write the runbook from the deploy outputs and infra code.
3. Write the evidence summary: gap | closed by | proof (test, scan, gate).
