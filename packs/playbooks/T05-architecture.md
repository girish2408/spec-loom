---
id: T05
title: Solution architecture + ADRs
role: solution-architect
reads: [docs/spec/brd.md, docs/spec/nfr.md, docs/spec/prd.md, docs/spec/guardrails.md, docs/spec/assumptions.md]
templates:
  docs/spec/architecture.md: architecture.md
  docs/spec/adr/0001-<decision>.md: adr.md
  docs/spec/decisions/DS-01-<decision>.md: decision-sheet.md
required_sections:
  docs/spec/architecture.md: ["## Context", "## Components", "## Data flow", "## Deployment", "## Quality attributes"]
done_when:
  - Uses only the company standard stack from the prompt; any deviation has an ADR explaining why.
  - Every component has a responsibility, an owner lane and the interfaces it exposes or calls.
  - Every NFR number from nfr.md is answered in Quality attributes with the design choice that meets it.
  - At least one ADR per significant decision (style, data store, auth, hosting), each with options considered.
  - A Mermaid diagram shows components and data flow.
  - Every ADR has a decision sheet in docs/spec/decisions/ with weighted criteria, scored options, a "Shortcuts rejected" table and grounding links to official vendor documentation (no blogs, no memory).
exit_verification:
  - "test -s docs/spec/architecture.md"
  - "grep -q '^## Context' docs/spec/architecture.md"
---

## Purpose
This is the map every builder follows. Contracts (T08, T09), infra (T07, T11) and all build lanes read it. Wrong
here means rework everywhere, which is why this task runs on the strongest model.

## Read first
- brd.md, nfr.md, prd.md, guardrails.md (if present), the stack and guardrails in the prompt.

## Steps
1. `## Context`: a system-context view — users, the product, every external system (email, payments, maps, SSO).
2. `## Components`: web app, mobile app, API, workers, database, storage, cache… For each: responsibility, lane,
   technology from the stack, interfaces.
3. `## Data flow`: walk through the two or three most important stories end to end, component by component.
4. `## Security architecture`: identity, authorisation model (roles from prd.md), secrets, encryption in transit
   and at rest, audit logging — mapped to the guardrails.
5. `## Deployment`: environments (from the Org Profile), what runs where on the target cloud, scaling,
   backups, how a release moves from staging to production.
6. `## Quality attributes`: a table NFR | target | how the design meets it | how we will test it.
7. `## Risks and trade-offs`.
8. ADRs in docs/spec/adr/ named `0001-<decision>.md`: context, options (at least two), decision, consequences.

## Common mistakes
- Microservices for a three-feature product. Choose the simplest architecture that meets the NFRs.
- Picking a technology outside the company stack because it is "better". Write an ADR or don't.
- A deployment section that ignores the guardrails' allowed services and regions.

## When the cloud is decided later
The run context then carries the portability catalogue for the candidate clouds. Design only with those
building blocks, put files, queues and messaging behind interfaces with a local adapter, add `## Portability`
to architecture.md and an ADR "Cloud decision deferred". See docs/specs/portability.md in SpecLoom.
