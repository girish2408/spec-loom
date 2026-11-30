# Architecture

```
 Portal (Next.js) ──► API (FastAPI) ──► Postgres  (projects, runs, nodes, ledger, lessons, audit, proposals)
                         │
                   Worker(s) ── lease runs ──► Engine ──► Task graph (compiled per run)
                         │                       │
                         │                 waves · lanes · locks · gates · approvals · budget
                         ▼                       ▼
                 Isolated sandbox engine ◄── one container per task, running the harness
                 (docker-in-docker, TLS)      (Claude Code / Codex / generic CLI)
```

| Part | What it does | Code |
|---|---|---|
| Intake | Turns the request into a project, questions and assumptions | `specloom/intake.py` |
| Compiler | Builds the task graph from the door (new, change, adopt), stack, guardrails and playbooks | `specloom/graph/compiler.py` |
| Scheduler | Orders ready tasks by critical path, honours locks, wait nodes and the parallel cap | `specloom/runner/scheduler.py` |
| Engine | Runs tasks, gates and fix loops, approvals, budgets | `specloom/runner/engine.py` |
| Gates | Tests, contracts, policy, code analysis, DAST, test integrity, goal coverage | `specloom/runner/gates.py` |
| Governance | Requirements baseline, change requests, hash-chained ledger, lessons | `specloom/governance.py` |
| Evidence | Fingerprints of every artifact, stale checks, exit verification | `specloom/evidence.py` |
| Sandbox | Locked-down containers, scoped credentials, no host Docker socket | `specloom/sandbox.py` |
| Evolution | Keeps packs current and turns run evidence into framework proposals | `specloom/evolution.py` |

Packs (`packs/`) are data, not code: stacks, guardrails, org profiles, playbooks, templates, roles and review guides.
Full detail: [architecture spec](../specs/architecture.md) and [enterprise spec](../specs/enterprise.md).
