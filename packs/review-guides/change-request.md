---
id: change_request
title: Approve a change request (before any code)
applies_to: [a.cr]
read: ["docs/spec/changes/", docs/spec/prd.md]
checklist:
  - Is this really a change to the approved requirements, and is the business reason clear?
  - Does the spec delta list every ADDED / MODIFIED / REMOVED item, with before and after?
  - Were existing story ids kept, and do new stories continue the numbering?
  - Is the impact analysis complete — lanes, files, contracts, data migrations, tests to re-run?
  - Is the risk level acceptable, and is there a rollback plan for any migration?
  - Does it conflict with another open change request in the ledger?
---
Change control: the requirements were fixed at the baseline. Approving this CR lets the builders change the product
to the new scope; when it is released the requirements are re-baselined under this CR id and recorded in the
ledger. Reject it to keep the current baseline.
