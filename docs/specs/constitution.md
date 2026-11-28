# SpecLoom Constitution

These articles are non-negotiable. Every spec, plan, task, and line of code — of SpecLoom itself and of every
product it builds — must comply. Gates enforce them; reviewers reject violations.

## Article I — Spec is the source of truth
Code is a build artifact of the spec. A behaviour that is not in the spec is a defect, and a spec change comes before
a code change.

## Article II — Ask, don't guess
Ambiguity becomes a clarify question or an explicit, logged assumption (`docs/spec/assumptions.md`). Agents never
silently invent requirements.

## Article III — Contracts before code
API contracts, data schemas, design tokens and event schemas are frozen before parallel build starts. Lanes build
against the frozen contracts and mocks, never against each other's unfinished code.

## Article IV — Isolated, accountable tasks
Every task declares the file globs it owns, runs in its own working copy, and returns evidence (files changed, checks
run, cost). Two running tasks may never own overlapping globs.

## Article V — Gates are code
Quality, security and policy are enforced by executable checks: tests, linters, SAST, secret scanning, dependency
scanning, policy-as-code, budget. A gate that cannot run fails closed.

## Article VI — Parallel by default
Edges in the task graph exist only where information must flow. Everything else runs concurrently.

## Article VII — Harness and cloud agnostic
The runner talks only to the Harness Adapter interface. Deployment happens only through cloud packs. No product code
may depend on SpecLoom.

## Article VIII — Output isolation
Every product lives in its own folder and Git repository, outside the SpecLoom source tree, containing zero
SpecLoom code. It must build and run without SpecLoom installed.

## Article IX — Hard cost governance
Every run has a budget. Every task has a token cap. The runner stops before a budget is exceeded, never after.

## Article X — Secrets never leave the vault
API keys and credentials come from the environment or a vault. They are never stored in the database, logged, or
written into generated products.

## Article XI — Behaviour is preserved on change
Change requests start with a failing test that reproduces the issue. Adoption of an existing app starts with
characterization tests that lock current behaviour. The original source of an adopted app is never modified.

## Article XII — The company's rules win
The active Org Profile and guardrail packs override defaults. Projects may tighten rules, never loosen them.
