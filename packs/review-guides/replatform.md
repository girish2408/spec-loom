---
id: replatform
title: Approve the move to a cloud
applies_to: [a.replatform]
read: [docs/spec/infra-plan.md, docs/spec/architecture.md]
checklist:
  - Does every building block in the product map to a managed service the company allows on this cloud?
  - Are the region, network rules, identity and secrets right for your guidelines?
  - Is the monthly cost per environment acceptable to the budget owner?
  - Are features, data model and APIs unchanged? (A change to them is a separate feature CR.)
  - Is the infra team ready to provision (request-file mode) or approve direct apply?
---
This takes the cloud decision that was deferred when the product was created. After approval SpecLoom writes the
infrastructure code and the cloud adapters, then deploys to the new cloud's environments. The ledger records the
decision under this change request.
