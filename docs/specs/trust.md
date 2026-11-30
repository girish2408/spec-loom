# Trust in output

How a team knows what produced a result, can explain it later, and can tell whether quality is improving.

## 1. Framework version stamp

At the start of each run, the engine writes `docs/governance/framework.json` into the product. It records:

- the SpecLoom version
- the Org Profile and guardrail versions
- the stack
- the core-rules hash
- a fingerprint of every playbook in use, including client overlays
- any pinned models

The run stores `run.framework_version` as `<specloom>+<fingerprint>`. Earlier stamps are kept as history (the last 20).

## 2. Upgrade path

`GET /products/upgrade?product=` compares the stamp with today's framework and lists what changed: version, guardrails, Org Profile, core rules, and changed or new playbooks.

- **Runs already in flight** keep the instructions they were compiled with, because instructions are frozen per task.
- **New change requests** use the current framework.
- **The next run** re-stamps the product.

## 3. Replay and rerun

`GET /runs/{id}/replay` returns a timeline for the run. For each task it shows:

- the harness and model
- the playbook and its version
- the hash of the prompt
- the loops used, the summary and the evidence commit

It also includes every approval and the event log.

`GET /runs/{id}/prompts` (admins only) returns the redacted prompts. Reading them is audited.

`POST /runs/{id}/rerun` creates a new project from the same request, compiled with today's framework. Replaying the two runs side by side shows what changed.

## 4. Model pinning

Org Profile `models.pinned.<tier>` fixes the exact model used for that tier, so behaviour does not drift when a provider updates its default. Every harness (Claude Code, Codex, generic) passes the pin through. The prompt log records the model that was actually used.

## 5. Quality over time

`GET /quality?product=` returns four measures:

| Measure | What it means |
|---|---|
| Defect escape rate | Ops or bug change requests raised after a release, per release |
| Human rework rate | Approvals sent back with changes, per approval |
| Code-quality score | 100 minus a weighted count of static-analysis findings per 1,000 lines of code |
| Issues caught by review | Findings raised by the three reviewers and fixed before merge |

## 6. Harness parity

`benchmarks/run.py parity a.json b.json …` compares benchmark runs of the same ideas on different harnesses. It fails when a harness is more than these gaps below the best one:

- 0.15 on delivery rate
- 0.20 on first-time gate pass rate

The `Harness parity` workflow runs this weekly across `claude_code`, `codex` and `generic`.
