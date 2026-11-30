---
id: T06
title: Threat model (STRIDE)
role: security-engineer
reads: [docs/spec/brd.md, docs/spec/prd.md, docs/spec/guardrails.md, docs/spec/nfr.md]
templates:
  docs/spec/threat-model.md: threat-model.md
required_sections:
  docs/spec/threat-model.md: ["## Assets", "## Trust boundaries", "## Threats", "## Mitigations", "## Residual risk"]
done_when:
  - Every asset (personal data, credentials, payments, admin functions) is listed with its sensitivity.
  - Every trust boundary has STRIDE threats considered (Spoofing, Tampering, Repudiation, Information disclosure, Denial of service, Elevation of privilege).
  - Every threat has a mitigation id (M-01…) that a builder can implement and a test can check.
  - Mitigations reference the guardrail, the OWASP ASVS 5.0.0 requirement and the OWASP Top 10:2025 / CWE Top 25 (2025) item they address.
exit_verification:
  - "test -s 'docs/spec/threat-model.md'"
  - "grep -q '^## Assets' 'docs/spec/threat-model.md'"
---

## Purpose
Security is designed in, not scanned in at the end. Builders and the code reviewer (T15) check their work against
your mitigation list, and the security gate looks for the controls you name.

## Read first
- brd.md and prd.md (what the product does and who uses it), guardrails.md, the security standard in the prompt.

## Steps
1. `## Assets`: table of asset | where it lives | sensitivity (public / internal / confidential / restricted).
2. `## Actors`: legitimate roles and attackers (anonymous internet user, malicious customer, insider).
3. `## Trust boundaries`: browser ↔ API, mobile ↔ API, API ↔ database, API ↔ third parties, CI ↔ cloud.
4. `## Threats`: table of id | boundary | STRIDE category | threat | likelihood | impact.
5. `## Mitigations`: table of id | threats covered | control | where implemented (lane) | how verified (test or scan).
6. `## Abuse cases`: three or more stories from the attacker's side (US-style), for T16 to test.
7. `## Residual risk`: what remains, and who must accept it.

## Common mistakes
- Generic lists copied from OWASP without tying them to this product's data and flows.
- Mitigations like "be secure". Write "rate limit /auth/login to 5 attempts per minute per IP".
