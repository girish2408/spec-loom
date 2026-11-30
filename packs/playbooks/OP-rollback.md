---
id: OP-rollback
title: "Ops: roll an environment back to a release"
role: devops-engineer
reads: ["deploy/{{environment}}/outputs.json", docs/spec/runbook.md, infra/]
done_when:
  - "Environment {{environment}} runs exactly the requested release."
  - Infrastructure is unchanged; only the application version moved.
  - "deploy/{{environment}}/outputs.json shows the rolled-back release and live URLs."
exit_verification:
  - "test -d deploy/{{environment}}"
---

## Purpose
A bad release is being undone, often under pressure. Do the minimum, safely, and leave a clear record.

## Steps
1. Confirm the working copy is at the requested tag.
2. Redeploy that version with the existing infra code and remote state — no infra changes.
3. If the bad release ran a database migration, follow the runbook's down-migration steps or stop and report.
4. Wait for health, then write outputs.json.
