---
id: provisioned
title: Infra team provisioned the requested resources
applies_to: [a.provisioned]
read: [infra/requests/, docs/spec/infra-plan.md]
checklist:
  - Every resource in the request exists, with the requested name, size, region and tags.
  - Deployment identity and vault secrets are created and handed back (no secret values in comments).
  - Network rules match the request.
---
For the infra team. Approve only after the resources exist; the deploy task then deploys the application onto them.
