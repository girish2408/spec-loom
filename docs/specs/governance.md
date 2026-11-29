# SpecLoom — Governance: baseline, change control, ledger, lessons learnt (v0.4)

Goal: once requirements are approved they are **fixed**. Every later change is a **change request (CR)**. Every
decision is written to an append-only **ledger** per product. Every problem a run hits becomes a **lesson**, and
approved lessons are fed into every future project, so the next product gets it right the first time.

## 1. Requirements baseline

1. In the new and adopt doors, a gate `g.req_baseline` runs right after the spec approval (`a.analyze` / `a.gap`).
   It records the SHA-256 of every baselined file in `docs/spec/baseline.json`, commits it, and writes a ledger
   entry `BL-<version>` (first baseline: `BL-1.0`). Contract and build work starts only after the baseline.
2. Baselined files are set by the Org Profile (`governance.baseline_files`); the default is intake, assumptions,
   guardrails, BRD, NFR, PRD, UX, architecture, threat model and infra plan.
3. **Fixed means fixed.** The finalize gate refuses to release when a baselined file differs from
   `baseline.json` ("requirements changed after the baseline without a change request").
4. A change run starts with `g.baseline_intact`: if someone edited a baselined file outside SpecLoom, the run stops
   before any work. Products without a baseline (older versions) pass with a note.
5. A change run that passes re-baselines at finalize: `baseline.json` gets the new spec version, the CR id and the
   list of baselined files the CR changed; the ledger gets `BL-<new version>`.

## 2. Change requests

1. Every change-door run **is** a CR. Its id (`CR-001`, `CR-002` … per product) names the branch
   (`change/cr-003-<slug>`) and the change files (`docs/spec/changes/cr-003*.md`).
2. A CR can be **raised** without starting work — from a run page or the Governance page ("Raise change request").
   It is recorded as `proposed`. Starting the change door from it links the run (`cr_ref`) and moves it on.
3. CR states, each an appended ledger entry: `proposed → in_progress → approved → delivered`, or `failed`,
   `cancelled`, `rejected`. The current state is the latest entry with that id.
4. Feature CRs get an approval **before any code**: `a.cr` "Approve change request (delta + impact)", Org Profile
   gate `change_request` (default: product-owner at L1/L2), review guide `change-request`. Bug CRs skip it (green
   tests are enough, product-spec §3) but are still recorded.
5. The CR delta task applies the delta to the baselined PRD (and NFR) itself, keeping story ids; the finalize gate
   re-baselines those files under the CR id.

## 3. Ledger

Append-only, hash-chained **per product** (keyed by the product folder), so it survives across runs and doors.

| Kind | Ref | Written when |
|---|---|---|
| baseline | `BL-<version>` | baseline gate; change finalize |
| change_request | `CR-nnn` | raised, started, approved, delivered, failed, cancelled |
| decision | `DEC-nnn` | every human approval decision (who, round, comment) |
| lessons_applied | `LA-nnn` | a run starts with lessons from earlier projects |
| release | `REL-<version>` | finalize: version, environments, live URLs |
| ops | `OPS-nnn` | rollback / destroy runs |

The finalize gate exports the ledger into the product repository as `docs/governance/ledger.md` and
`ledger.json`, so the product carries its own history. `GET /governance/ledger` verifies the chain.

## 4. Lessons learnt

1. **Capture (automatic).** A lesson is raised when:
   - a gate fails and sends work back (source `gate`),
   - a reviewer requests changes or rejects (source `review`, guidance = the reviewer's words),
   - a task's first attempt fails its own checks (source `task_loop`).
   Each lesson names the playbooks it applies to (the fix targets' playbooks), a scope (`cloud` for infra and
   deploy playbooks, `stack` for build playbooks, otherwise universal) and a signature (source + playbooks +
   normalised first line). The same signature in the same Org Profile increments `occurrences` instead of adding a
   new lesson.
2. **Curate (human).** Lessons start `proposed`. An architect (or admin) edits the wording and **activates** or
   **retires** them on the Governance page. Org Profile `lessons.auto_activate: true` skips the review.
3. **Apply (automatic).** When a project is compiled, every active lesson whose playbook and scope match is added
   to that task's instructions under "Lessons from earlier projects" (at most `lessons.max_per_task`, most frequent
   first). The intake review shows how many will be applied; the ledger records `LA-nnn`.
4. **Measure.** `times_applied` counts uses. If an active lesson's problem happens again in a run that applied it,
   `recurrences` goes up: the lesson is not working, so turn it into a playbook rule (`packs/playbooks/`).
5. The product gets `docs/governance/lessons-learnt.md`: lessons raised by its runs and lessons applied to it.
6. `GET /lessons/export` returns the library as markdown for review boards.

## 5. Roles

| Action | Role |
|---|---|
| Raise a CR | requester |
| Approve a CR (`a.cr`) | Org Profile `approval_chain.change_request` |
| Edit, activate, retire lessons | architect (or admin) |
| Read ledger and lessons | viewer |
