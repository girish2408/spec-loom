---
id: OP-destroy
title: "Ops: destroy an environment"
role: devops-engineer
reads: ["deploy/{{environment}}/outputs.json", infra/]
done_when:
  - "Every resource of environment {{environment}} is removed from the cloud (the infra-gone gate checks this)."
  - "No resource of any other environment is touched."
  - "deploy/{{environment}}/outputs.json is {\"destroyed\": true, \"resources\": []}."
exit_verification:
  - "test -d deploy/{{environment}}"
---

## Purpose
Destroying is irreversible. Scope is everything: one environment, nothing else.

## Steps
1. Select the state for this environment only and run a destroy plan first; check it lists only this environment.
2. Destroy. Remove leftovers the state did not manage (for example DNS records) only if outputs.json lists them.
3. Write outputs.json.
