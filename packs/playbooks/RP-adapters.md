---
id: RP-adapters
title: "Move to cloud: cloud adapters"
role: backend-engineer
reads: [docs/spec/architecture.md, docs/spec/infra-plan.md, "the existing adapters/ folders and their interfaces"]
done_when:
  - "Every interface-backed capability (files, queues, messaging) has an adapter for {{cloud}} next to the local one."
  - The adapter is chosen by configuration (environment variable), so the same build runs locally and in the cloud.
  - Cloud SDK imports appear only inside adapters/ folders (the portability gate checks this).
  - Each new adapter has tests; the local adapters' tests still pass.
  - .env.example lists every new variable with placeholder values; secrets come from the platform vault.
exit_verification:
  - "test -n \"$(find . -path '*adapters*' -type f -not -path './node_modules/*' | head -1)\""
---

## Purpose
The product was built portable: business code talks to small interfaces, and a local adapter (for example MinIO for
files) sits behind each one. Moving to {{cloud}} means adding one adapter per interface — not touching features,
data model or APIs.

## Steps
1. Find every interface with only a local adapter (look in `adapters/` folders and architecture.md `## Portability`).
2. For each, write the {{cloud}} adapter using the managed service from infra-plan.md, in the same `adapters/`
   folder.
3. Add configuration to choose the adapter (for example `FILE_STORE=s3|azure_blob|gcs|local`), defaulting to local.
4. Use the platform identity (managed identity / IAM role / workload identity) rather than keys wherever the cloud
   allows it.
5. Write tests: a contract test shared by all adapters of an interface, plus unit tests with the SDK mocked.

## Common mistakes
- Calling the cloud SDK from business code "just once". The portability gate sends it back.
- Removing the local adapter. Developers and tests still need it.
- Changing an API or a table while you are here. That is a separate feature change request.
