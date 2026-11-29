---
id: promote
title: Promote to the next environment
applies_to: ["a.promote.*"]
read: ["deploy/*/outputs.json", tests/perf/README.md]
checklist:
  - Open the previous environment's URL and try the main flows yourself.
  - Did the live-health, contract and performance gates pass there?
  - Is the same release tag going forward (no untested changes)?
  - Is the change window agreed with operations and users informed?
  - Is a rollback plan known (runbook → Rollback)?
---
Promotion deploys the exact release you just tested to the next environment, usually production.
