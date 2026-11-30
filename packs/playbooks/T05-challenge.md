---
id: T05-challenge
title: Adversarial review of architecture decisions
role: solution-architect
reads: [docs/spec/architecture.md, docs/spec/adr/, docs/spec/decisions/, docs/spec/nfr.md, docs/spec/guardrails.md]
required_sections:
  docs/spec/adr-challenge.md: ["## Challenges", "## Summary"]
done_when:
  - Every ADR and decision sheet has its own section under Challenges.
  - Each section argues the strongest case against the chosen option (cost, failure modes, scale, lock-in, security, operability) and names a cheaper or simpler alternative if one exists.
  - Every factual claim about a product or service cites its official documentation.
  - 'Each section ends with "Holds: yes" or "Holds: no — <what must change>".'
  - 'The Summary lists every "Holds: no" item; the spec consistency gate sends those back to the architect.'
exit_verification:
  - test -s docs/spec/adr-challenge.md
  - grep -q "^## Summary" docs/spec/adr-challenge.md
---

## Purpose
Architecture decisions are cheap to change now and expensive after the build. Your job is to try to break them
before the builders start. You are not the author: you may not edit ADRs or decision sheets — you write the
challenge, and the architect answers it.

## Steps
1. Read architecture.md, every ADR and every decision sheet.
2. For each decision, ask: what happens at 10x load? when the provider has an outage? when the team must move
   cloud? what does it cost per month at the NFR's volume? which shortcut is hiding inside it?
3. Check each claim against the vendor's official documentation (limits, pricing, SLAs) and cite the page.
4. Decide honestly. "Holds: yes" is a good outcome when the decision survives the attack.

## Common mistakes
- Restating the ADR instead of attacking it.
- Objections without evidence ("might not scale") — give the number or the documented limit.
- Proposing a different stack the guardrails do not allow.
