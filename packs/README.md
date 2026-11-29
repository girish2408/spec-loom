# packs/ — how your company works, written down once

Everything SpecLoom does that a company might want to change lives here, as YAML or markdown. No Python.

| Folder | What it decides | Format |
|---|---|---|
| `org-profiles/` | Approval chain, roles, environments, standards, budgets, review model | YAML |
| `stacks/` | The company standard stack, folder layout, lint/test command per lane | YAML |
| `guardrails/` | Allowed clouds/regions/services, security rules, policy checks, steering text | YAML + markdown |
| `clouds/` | Deployment targets and how to deploy and verify on each | YAML |
| `portability/` | For "cloud decided later": the building blocks every cloud offers, adapter folders, cloud-SDK patterns | YAML |
| `playbooks/` | **How each task does its job**: steps, files to read, templates, required headings, definition of done | markdown |
| `templates/` | The skeleton of every document a product gets (BRD, NFR, PRD, ADR, threat model, runbook, …) | markdown |
| `roles/` | Who each agent is (business analyst, solution architect, code reviewer, …) | markdown |
| `review-guides/` | What a human checks at each approval | markdown |

## The task library

| Playbook | Task | Writes (in the product's `docs/spec/` unless noted) |
|---|---|---|
| `T00` | Your guidelines → checklist | guardrails.md, guardrails.yaml |
| `T01` | Clarify requirement | intake.md, assumptions.md |
| `T02` | Business requirements | brd.md, nfr.md |
| `T03` | Features + user stories | prd.md |
| `T04` | UX flows + screens | ux.md |
| `T05` | Architecture + ADRs | architecture.md, adr/*.md |
| `T06` | Threat model (STRIDE) | threat-model.md |
| `T07` | Infrastructure plan | infra-plan.md |
| `T08` | API contract | contracts/openapi.yaml |
| `T09` | Data schema | contracts/schema.sql |
| `T10` | Design tokens | contracts/design-tokens.json |
| `T11` | Infra as code + CI | infra/, Dockerfiles, CI (infra/requests/ in request-file mode) |
| `build` | T12 backend · T13 web · T14 mobile, per feature group | the lane's code and tests |
| `T15` | Code review | reviews/<lane>.md |
| `T16` | Test plan + end-to-end tests | test-plan.md, tests/e2e/ |
| `T17` | Deploy per environment | deploy/<env>/outputs.json, README |
| `T18` | Smoke, scalability, latency | tests/perf/ |
| `T19` | Traceability, release notes, runbook | traceability.md, release-notes.md, runbook.md |
| `CR-*` | Change door: reproduce, clarify, delta, impact | tests/regression/, changes/<id>*.md |
| `AD-*` | Adopt door: stack, coverage, reverse specs, characterization, gap plan, evidence | assessment/, prd.md, contracts/, gap-plan.md |
| `OP-*` | Ops: rollback, destroy | deploy/<env>/outputs.json |

## A playbook file

```markdown
---
id: T05                                  # which task this drives
title: Solution architecture + ADRs
role: solution-architect                 # persona from roles/
reads: [docs/spec/brd.md, docs/spec/nfr.md]
templates:                               # output file -> template in templates/
  docs/spec/architecture.md: architecture.md
required_sections:                       # the task's own loop checks these headings (40+ words each)
  docs/spec/architecture.md: ["## Context", "## Components", "## Deployment"]
done_when:                               # shown to the agent, on the board, and in L0 sign-offs
  - Uses only the company standard stack; any deviation has an ADR.
---
## Purpose
…
## Steps
…
```

Placeholders filled in per task: `{{lane}}`, `{{scope}}`, `{{verb}}`, `{{environment}}`, `{{cloud}}`,
`{{region}}`, `{{change_id}}`, `{{product}}`.

## Your company's own versions (overlay)

Don't edit the defaults if you want to keep upgrading SpecLoom. Put your versions in an overlay and name it in your
Org Profile:

```yaml
# packs/org-profiles/acme.yaml
playbooks:
  overlay: overlays/acme        # packs/overlays/acme/{playbooks,templates,roles,review-guides}/
```

A playbook, role or review guide in the overlay replaces the default with the same `id`; a template replaces the
default with the same file name. Everything else falls back to the defaults. The Org Profile page in the portal
shows which files come from your overlay.
