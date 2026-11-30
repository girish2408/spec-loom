---
id: T07
title: Infrastructure plan vs guardrails
role: cloud-architect
reads: [docs/spec/brd.md, docs/spec/nfr.md, docs/spec/guardrails.yaml, docs/spec/guardrails.md]
templates:
  docs/spec/infra-plan.md: infra-plan.md
required_sections:
  docs/spec/infra-plan.md: ["## Resources", "## Environments", "## Network", "## Cost", "## Guardrail compliance"]
done_when:
  - Every resource is an allowed service in an allowed region, with the required tags listed.
  - Each environment (from the Org Profile) has its own sizing; production meets the NFR availability target.
  - A monthly cost estimate per environment with the assumptions behind it.
  - A compliance table maps every guardrail rule to how this plan satisfies it (or why it does not apply).
  - If provisioning mode is request-file, the plan is written so the infra team can provision from it alone.
exit_verification:
  - "test -s 'docs/spec/infra-plan.md'"
  - "grep -q '^## Resources' 'docs/spec/infra-plan.md'"
---

## Purpose
This plan decides what the company will pay for and what its security team must approve. T11 writes the infra code
from it, the policy gate checks the code against the same rules, and in request-file mode the infra team builds
exactly this list.

## Read first
- nfr.md (capacity, availability), architecture.md if it already exists, guardrails.yaml / guardrails.md, the cloud
  target and region in the prompt.

## Steps
1. `## Resources`: table of name | cloud service | purpose | SKU / size | region | tags. Use the naming rule from
   the guardrails, otherwise `<product>-<env>-<resource>`.
2. `## Environments`: what differs between staging and production (size, replicas, backups, access).
3. `## Network`: public entry points, private endpoints, egress, DNS, TLS certificates.
4. `## Identity and secrets`: managed identities, which secrets live in the vault, who can read them.
5. `## Observability`: logs, metrics, alerts, retention.
6. `## Backup and recovery`: what is backed up, how often, how restore is tested — meeting RPO/RTO from nfr.md.
7. `## Cost`: table per environment per month, with a total and the main cost drivers.
8. `## Guardrail compliance`: table of rule | how satisfied | evidence (resource or setting).

## Common mistakes
- A service the guardrails forbid, even "just for staging".
- Production and staging sharing one database.
- No cost estimate: the release approver needs it.

## When the cloud is decided later
Plan the resources in cloud-neutral terms (the catalogue's "Use now" column), then add `## Cloud comparison`:
the same resources mapped to each candidate cloud, with a monthly cost per environment for each.
