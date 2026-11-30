---
id: T01
title: Clarify requirement + assumptions
role: business-analyst
reads: ["The intake in the prompt (idea, platforms, features, constraints)"]
templates:
  docs/spec/intake.md: intake.md
  docs/spec/assumptions.md: assumptions.md
required_sections:
  docs/spec/intake.md: ["## Goals", "## Users", "## Scope", "## Out of scope"]
done_when:
  - intake.md restates the idea in the requester's language, with goals that can be measured.
  - Every user type is named, with what they need from the product.
  - Scope lists every feature from the intake; out of scope lists what we deliberately will not build in v1.
  - Every gap in the intake is answered by a numbered assumption (A-01, A-02, …) with a reason and an impact.
exit_verification:
  - "test -s docs/spec/intake.md"
  - "grep -q '^## Goals' docs/spec/intake.md"
---

## Purpose
Everything downstream is built on this file. A vague intake becomes a vague BRD, then the wrong product. Your job
is to make the idea precise and to make every guess visible, so a reviewer can correct it in one place.

## Read first
- The product name, description, platforms and features in the prompt.
- Any guidelines or constraints the requester gave.

## Steps
1. Write the problem in two or three sentences: who has it, how often, what it costs them today.
2. Turn the idea into 3–5 goals. Each goal has a measure ("a shop owner confirms an order in under 30 seconds").
3. Name the users and roles (customer, admin, staff…). For each: what they do, on which platform.
4. Scope: copy every feature from the intake as an F-list. Add only features the idea cannot work without
   (sign-in, for example) and mark them `(implied)`.
5. Out of scope: write at least three things a reader might expect but v1 will not do.
6. Assumptions: for each open question (payments? languages? offline? data retention?) write the answer you
   chose, why, and what changes if the answer is different.

## Ask, don't guess
You cannot ask the requester during the run. When you would ask, write the question as an assumption instead,
choose the safest reasonable answer, and mark it `needs confirmation`. The spec review will show it to a human.

## Common mistakes
- Copying the idea word for word. Restate it; precision is the point.
- Goals without numbers.
- Hiding a big decision (for example "no payments in v1") inside a paragraph instead of an assumption.
