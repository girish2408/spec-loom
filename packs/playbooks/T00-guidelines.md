---
id: T00
title: Your guidelines → enforceable checklist
role: compliance-analyst
reads: ["The company guidelines given in the prompt"]
templates:
  docs/spec/guardrails.md: guardrails.md
required_sections:
  docs/spec/guardrails.md: ["## Infrastructure", "## Security", "## Delivery"]
done_when:
  - Every rule in the source guidelines appears once in guardrails.md, with the source line quoted.
  - guardrails.yaml has exactly the lists allowed_regions, allowed_services, forbidden_services, required_tags, security_controls.
  - Every item in guardrails.yaml can be traced to a rule in guardrails.md.
  - Rules that are unclear or contradict each other are listed in assumptions.md with the reading you chose.
exit_verification:
  - "test -s docs/spec/guardrails.md"
  - "grep -q '^## Infrastructure' docs/spec/guardrails.md"
---

## Purpose
The company gave SpecLoom its own infrastructure and security rules, usually as a long document written for
people. Later tasks (infra plan, infra code, review, policy gate) need those rules as a short, exact checklist a
machine can check. You are the translator: nothing gets lost, nothing gets invented.

## Read first
- The guidelines text in the prompt (the section "The company's own infra & security guidelines").
- The guardrail pack summary in the prompt (the defaults these guidelines override).

## Steps
1. Read the whole guidelines document once without writing anything. Note its structure.
2. Pull out every rule that changes what we may build or how: regions, allowed and forbidden services, network
   rules (public endpoints, private links), identity (SSO, managed identity), secrets, encryption, logging,
   tagging, naming, backup, data residency, approval and change-management steps.
3. Write each rule in plain language under the right heading of guardrails.md. Quote the source line in a
   `> Source:` line under it. One rule per bullet.
4. Normalise to guardrails.yaml. Use the cloud's own service names (for example `container-apps`,
   `postgres-flexible`, `key-vault`), lower-case, kebab-case.
5. A rule that cannot be checked by a machine (for example "the CAB must approve") goes into guardrails.md under
   `## Delivery` only, not into the YAML.
6. Where two rules conflict, pick the stricter one and record the conflict in assumptions.md.

## Common mistakes
- Adding "best practice" rules the document never states. If it is not in the source, it is not a rule.
- Summarising three rules into one bullet: a gate can then only check one of them.
- Leaving `allowed_regions` empty because the document says "UAE": map it to the cloud's real region ids.
