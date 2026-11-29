---
id: contracts
title: Approve the frozen contracts
applies_to: [a.contracts]
read: [docs/spec/contracts/openapi.yaml, docs/spec/contracts/schema.sql, docs/spec/contracts/design-tokens.json]
checklist:
  - Does every user story have the API operations it needs?
  - Are authentication and roles on every operation as you expect?
  - Do the data objects and fields match the business language?
  - Are brand colours and fonts right in the design tokens?
---
After this approval the contracts are frozen and every builder codes against them in parallel. Changing them later
means a change request.
