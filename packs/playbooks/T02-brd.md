---
id: T02
title: Business requirements (BRD) + non-functional requirements
role: product-manager
reads: [docs/spec/intake.md, docs/spec/assumptions.md, docs/spec/guardrails.md]
templates:
  docs/spec/brd.md: brd.md
  docs/spec/nfr.md: nfr.md
required_sections:
  docs/spec/brd.md: ["## Problem", "## Objectives", "## KPIs", "## Constraints", "## Risks"]
  docs/spec/nfr.md: ["## Performance", "## Availability", "## Security", "## Accessibility"]
done_when:
  - Every objective has at least one KPI with a target number and how it is measured.
  - Constraints include budget, deadline (if given), platforms, the company stack and the guardrails.
  - Risks have a likelihood, an impact and a mitigation.
  - nfr.md gives a number for every quality attribute (p95 latency, uptime, RPO/RTO, max users) — no adjectives.
exit_verification:
  - "test -s docs/spec/brd.md"
  - "test -s docs/spec/nfr.md"
  - "grep -q '^## Problem' docs/spec/brd.md"
  - "grep -q '^## Performance' docs/spec/nfr.md"
---

## Purpose
The BRD tells a business reader why we are building this and how we will know it worked. The NFR file tells the
engineers how good it has to be. T05 (architecture), T07 (infra) and T18 (performance tests) read your numbers.

## Read first
- docs/spec/intake.md and docs/spec/assumptions.md from T01.
- docs/spec/guardrails.md if it exists (the company's own rules).

## Steps
1. Problem: who, what, cost of doing nothing.
2. Objectives: 3–5, each tied to a goal in intake.md.
3. KPIs: a table of KPI | target | how measured | when.
4. Stakeholders: requester, users, approvers, operators.
5. Constraints: technical (stack, platforms, cloud, regions), business (budget, dates), legal (data residency).
6. Risks: a table of risk | likelihood | impact | mitigation | owner. Include delivery, security and adoption risks.
7. nfr.md: performance (p95 API latency, page load), capacity (users, requests per second, data size),
   availability (uptime target, RPO, RTO), security (from the guardrails), accessibility (from the Org Profile),
   localisation, observability (logs, metrics, alerts), retention.

## Common mistakes
- "The system should be fast." Write "p95 < 500 ms at 100 concurrent users".
- Inventing a budget or a deadline the intake never gave: write it as an assumption instead.
- NFR numbers that contradict the guardrails (for example a region the company does not allow).
