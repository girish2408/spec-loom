# Keeping SpecLoom current and letting it learn (evolution.md)

SpecLoom gets better in two ways: the world changes (new OWASP lists, new CVEs, new tool versions) and SpecLoom's own
runs teach it (lessons, gate failures, change requests). Both feed one queue of **framework proposals** that humans
accept or reject. Nothing in the packs changes on its own: every change is a pull request that has to pass the
benchmark without getting worse.

```
 outside world                          inside world (every run)
 ─────────────                          ────────────────────────
 standards.yaml review dates            lessons (occurrences, recurrences, applied)
 pack `reviewed` + review_every_days    gate results per check (fail rate, fix loops)
 pinned tool versions vs. releases      ledger (change requests per product)
          │                                         │
          └──────────────► evolution.scan() ◄───────┘      daily in the worker, on demand in the portal,
                                  │                        weekly in .github/workflows/framework-health.yml
                                  ▼
                       framework proposals (open)  ──►  Framework health page
                                  │  accept
                                  ▼
               pull request to packs/ (playbook rule, pack threshold, tool pin, standard)
                                  │  CI: tests + benchmark compare (no regression)
                                  ▼
               merged → pack version bump → docs/framework-changelog.md → next runs use it
```

## 1. Freshness (the outside world)
- Every guardrail pack has `reviewed: <date>` and `review_every_days`. `packs/standards.yaml` lists each standard with
  its current version, source and `checked` date, and each analysis tool with its pinned version (the sandbox
  Dockerfile `ARG`) and repository.
- `evolution.freshness()` reports: packs past their review date, `standards.yaml` past its review date, and (in the
  weekly workflow, which can reach GitHub) tools whose latest release is newer than the pin.
- Dependabot keeps SpecLoom's own Python, npm, Docker and GitHub Actions dependencies patched.

## 2. Learning (the inside world)
`evolution.proposals()` turns evidence into proposals. Each has a stable `signature`, so a rescan updates the same
proposal instead of adding a duplicate, and a rejected proposal is not reopened unless its evidence doubles.

| Kind | Trigger | Proposed change |
|---|---|---|
| `promote_lesson` | active lesson with ≥ 3 occurrences, or that recurred after being applied | turn the lesson into a rule in its playbooks' `rules:` (and a gate check if it can be checked) |
| `absorb_lesson` | active lesson applied ≥ 10 times with no recurrence | move it into the playbook text permanently and retire the lesson (shorter prompts) |
| `hot_gate` | a gate check failed first time in ≥ 30 % of its last ≥ 5 runs | strengthen the playbooks that feed that gate; consider a cheaper earlier check |
| `cr_churn` | products average ≥ 2 change requests after their baseline | strengthen requirement playbooks (T02–T04): more questions, more acceptance criteria |
| `stale_pack` / `stale_standards` | review date passed | re-check the standards and tools, update the pack, bump its version |

## 3. Deciding and shipping a change
- Architects and admins accept or reject proposals (`POST /evolution/proposals/{id}`), with a note. Every decision is
  audited. Accepted proposals appear in `GET /evolution/changes.md`, a ready-to-paste changelog and PR description.
- A pack change bumps the pack's `version` and `reviewed` date and adds an entry to `docs/framework-changelog.md`.
- CI runs the test suite and `benchmarks/run.py --compare` against the last scorecard: a change that lowers pass rate,
  raises fix loops or cost beyond the targets is not merged.
- Companies change their own packs with `extends:` (they keep receiving upstream updates) and can send improvements
  upstream the same way.

## 4. Where it runs
- Worker: `evolution.scan()` once a day (`SPECLOOM_EVOLUTION_HOURS`, default 24; 0 turns it off) for every tenant.
- Portal: Framework health page shows freshness, open proposals and their evidence, with accept/reject.
- GitHub: `framework-health.yml` every Monday runs the security scans, checks tool releases and review dates and opens
  or updates one "Framework health" issue.
