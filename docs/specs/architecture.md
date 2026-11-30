# SpecLoom — Architecture (v0.1)

## 1. Layers
| # | Layer | v0.1 implementation | Location |
|---|---|---|---|
| 1 | Portal | Next.js (App Router, TypeScript) | `apps/web` |
| 2 | API | FastAPI + SQLAlchemy 2, Postgres (SQLite for tests) | `apps/api/specloom/main.py` |
| 3 | Intake | Door-specific validation + clarify questions | `specloom/intake.py` |
| 4 | Graph compiler | Intake + packs → task graph (waves, lanes, gates) → DOT | `specloom/graph/` |
| 5 | Runner | asyncio scheduler, bounded parallelism, retries, gates, resume | `specloom/runner/` |
| 6 | Harness Adapter Layer | simulated, claude_code, codex, generic | `specloom/harness/` |
| 7 | Workspace | Product folder + Git repo outside framework; branches for changes | `specloom/workspace.py` |
| 8 | Governance | Guardrail packs, Org Profile, budget governor, gates | `packs/`, `specloom/packs.py` |

Since v0.3 the runner executes in a separate worker process (see enterprise.md §1, §3); for development it can be embedded in the API. It is written against a `RunStore` and `HarnessAdapter`
boundary so it can move to a separate worker (and later a cloud worker) without changing the API contract.

## 2. Data model
- **Project** — id, name, slug, door (`new|change|adopt`), workspace_path, source (path or Git URL), stack,
  guardrail pack, org profile, intake (JSON), created_at.
- **Run** — id, project_id, status (`draft|running|waiting|paused|passed|failed|cancelled|interrupted`),
  harness, autonomy, budget_usd, spent_usd, max_parallel, dot (text), started_at, finished_at.
- **Node** — run_id, key (e.g. `w3.build.web.f02`), title, wave, lane, role, handler (`agent|gate|approval`), tier,
  depends_on (list), owns (list of globs), status, attempts, max_attempts, cost_usd, summary, started_at, finished_at.
- **Event** — run_id, seq, node_key, level, message, created_at. Streamed to the portal via SSE.
- **Approval** — run_id, node_key, title, approver_role, status (`pending|approved|rejected`), comment.

## 3. Graph format
A run's graph is a DAG of nodes. Each node has a `wave` (column on the board) and a `lane` (row). Exported as
Graphviz DOT:

```dot
digraph run_42 {
  graph [goal="ClinicQ", budget_usd=300];
  "w1.prd" [handler=agent, role=pm, wave=1, lane=product, tier=standard];
  "g.analyze" [handler=approval, wave=1, approver=architect];
  "w1.prd" -> "g.analyze";
}
```

Handlers:
| Handler | Behaviour |
|---|---|
| `agent` | Render the task envelope and call the selected harness |
| `gate` | Run automated checks (tests, scans, policy, budget); fails closed |
| `approval` | Create an Approval; pause until a human decides (skipped at L3, and at L2 unless it is a key gate) |

Per-door graphs:
- **new** — the 19-task spine (T01–T19); build tasks fan out per lane × feature group:

  | Wave | Tasks (parallel where no arrow) | Gate after |
  |---|---|---|
  | W0 | T01 clarify | — |
  | W1 | T02 BRD → {T03 stories → T04 UX, T05 architecture, T06 threat model, T07 infra plan} | spec consistency + approval |
  | W2 | T08 API · T09 data · T10 tokens · T11 IaC/CI | contract freeze |
  | W3 | T12 backend · T13 web · T14 mobile (per feature group) → T15 code review | review verdicts |
  | W4 | T16 e2e | full test suite · security scan · release approval |
  | W5 | T17 deploy → T18 smoke/scalability/latency (k6) | smoke · performance thresholds |
  | W6 | T19 traceability + release notes | finalize v1.0.0 |
- **change**: W0 reproduce (failing test) → W1 spec delta + impact map → W3 fix per affected lane → W4 full suite
  → gate merge (auto for bugs when suite passes) → W6 spec version bump.
- **adopt**: W0 assess {stack scan, security scan, coverage} → W1 reverse-spec {spec, api, schema, ui inventory}
  → W1 characterization tests → approval gap plan → W3 migrate per lane to company stack → W4 parity + full suite →
  gate certify → W6 evidence pack.

## 4. Scheduler
1. A node is **ready** when all `depends_on` nodes are `passed` or `skipped`.
2. Up to `max_parallel` ready nodes run at once; a ready node whose `owns` globs overlap a running node waits.
3. A failed node retries up to `max_attempts` (default 2); then the run fails and dependents are skipped.
4. Before each agent node the budget governor checks `spent + estimate <= budget`; otherwise the run fails with
   `budget_exceeded`.
5. On API restart, runs left `running` become `interrupted`; **Resume** re-queues every node not `passed`.
6. **Converge loop.** A gate may declare `fix_targets` (the agent tasks that can fix what it checks) and
   `max_loops` (default 3). When such a gate fails and loops remain, the runner: attaches the failure as
   `feedback` to each fix target, resets the targets and everything downstream of them (including the gate) to
   `pending`, withdraws any approvals in that range so humans re-approve the new output, and continues. Results of
   tasks that were reset while still running are discarded. When no loops remain, the gate fails and the run fails.

   | Gate | Fix targets |
   |---|---|
   | Spec consistency | Wave 1 spec tasks |
   | Test suite | Build tasks (+ e2e task) |
   | Security / policy scan | Build tasks |
   | Smoke test | Deploy task |
   | Code review verdicts | Build tasks |
   | Performance thresholds | Performance task |
7. **Task loop.** Every agent task runs do → check → fix up to `SPECLOOM_TASK_LOOPS` (default 3) times before it
   may pass. Checks: every literal owned path exists and is non-empty; owned globs produced at least one file;
   required headings (`params.sections`) are present; for code lanes with a real harness, the lane's lint and test
   commands pass. Failures are sent back to the same agent as feedback. On success the task's owned paths are
   committed; uncommitted changes no running task owns are reverted (Article IV). A task still failing after its
   last loop fails the run (subject to the gate fix loops upstream).

8. **Playbooks.** The compiler decides *where* a task sits (wave, lane, dependencies, owned paths). What the agent
   is *told* comes from markdown in `packs/` (see §6): after the graph is built, `apply_playbooks()` replaces each
   agent's one-line instruction with: its role persona (`packs/roles/`), the one-liner as "This run" context, the
   playbook body (`packs/playbooks/<id>.md`), the files to read first, the template for every document it writes
   (`packs/templates/`), the required headings, and the definition of done. The playbook's `required_sections`
   become the task loop's heading checks (rule 7). `attach_review_guides()` gives every approval its checklist from
   `packs/review-guides/`; an L0 sign-off also lists the task's own definition of done. An Org Profile may name an
   overlay (`playbooks: {overlay: overlays/<company>}`) whose files replace defaults with the same id; the overlay
   must live inside the packs folder. Playbook ids: `T00`–`T11`, `build` (T12–T14 per lane), `T15`–`T19`, `CR-*`
   (change door), `AD-*` (adopt door), `OP-*` (rollback, destroy). Placeholders: `{{lane}}`, `{{scope}}`, `{{verb}}`,
   `{{environment}}`, `{{cloud}}`, `{{region}}`, `{{change_id}}`, `{{product}}`.

9. **Governance.** Requirements baseline (`g.req_baseline`, `g.baseline_intact`, finalize drift check), change
   requests (`a.cr`), the per-product ledger and the lessons-learnt library are specified in
   [governance.md](governance.md). Lessons are matched to tasks by playbook id in `apply_playbooks()`.
10. **Cloud decided later.** `_apply_portability()` adds the portability catalogue to T05/T07/T11/build tasks and the
   `g.portable` gate; `_graph_replatform()` builds the "Move to cloud" change request. See
   [portability.md](portability.md).

## 5. Harness Adapter interface
```python
class HarnessAdapter(Protocol):
    id: str
    def available(self) -> tuple[bool, str]: ...
    async def run(self, task: TaskEnvelope, workdir: Path, emit: Emit) -> TaskResult: ...
```
`TaskEnvelope` = node key, role, title, instructions, context (spec excerpts, guardrail rules, stack), owns,
acceptance checks, tier. `TaskResult` = ok, summary, files_changed, cost_usd.

Every adapter receives the same rendered `AGENTS.md`-style instruction block built from the constitution, the Org
Profile and the guardrail pack, so behaviour is consistent across harnesses.

## 6. Packs
- `packs/stacks/*.yaml` — company standard stacks: layers, scaffolding hints, lint/test commands per lane.
- `packs/guardrails/<name>/pack.yaml` + `steering/*.md` + `policies/*` — cloud, security, cost, provisioning rules.
- `packs/org-profiles/*.yaml` — approval chain, standards, default stack, default guardrail pack, budgets.
- `packs/playbooks/*.md` — one per task: front matter (`id`, `title`, `role`, `reads`, `templates`,
  `required_sections`, `done_when`) and the steps, in markdown.
- `packs/templates/*.md` — skeletons for the documents a product gets (intake, assumptions, BRD, NFR, PRD, UX,
  architecture, ADR, threat model, infra plan, infra request, review, test plan, traceability, release notes,
  runbook, change intake/delta/impact, assessment, gap plan).
- `packs/roles/*.md` — the persona each agent role takes.
- `packs/review-guides/*.md` — what a human checks at each approval (`applies_to` node-key patterns).

## 7. Output isolation
`workspace.create_product()` resolves the target under `SPECLOOM_WORKSPACE` and refuses any path inside the
SpecLoom source tree. The product repo receives only product files and `docs/spec/` (plain markdown). Run history
stays in the SpecLoom database.

## 8. Evolution to cloud
| Step | Change |
|---|---|
| 1 | Move runner into a worker process consuming a queue (Redis/Postgres) |
| 2 | Per-task Docker/Firecracker sandboxes |
| 3 | Durable orchestration (Temporal) for long runs |
| 4 | Remote workers in the customer's cloud; portal + API as hosted control plane |
| 5 | SSO, RBAC, tenants, ticket intake |

## 9. Scheduler details (`runner/scheduler.py`)
Pure functions, identical on every worker.
- **Edges.** A normal edge needs the upstream task passed, skipped or deferred. A `complete` edge
  (`params.complete_deps`) only needs it finished, whatever the outcome; reports and retros use it.
- **Named locks** (`params.locks`). Tasks with the same lock never run together. The compiler adds `write:<lane>`
  (one writer per lane tree), `merge` (merges are serialized) and `deploy:<env>` (one deployment per environment).
- **Work packages.** Two agent tasks that could run at the same time, write overlapping paths and share no lock are a
  compile error.
- **Wait nodes** (approvals, external dependencies, review windows) do not take a parallel slot.
- **Order.** Longest remaining critical path first (`params.estimate_h`, defaulted from the model tier), then wave,
  then key.
- **Atomic claim.** `pending → running` is a compare-and-set update, so two workers never start the same task.
- **Plan view** (`GET /runs/{id}/plan`): waves, the critical path, earliest start and slack per task.

## 10. Story breakdown (`stories.py`)
When the requirements baseline passes, the feature-group build tasks are replaced by one task per story and lane:
- The PRD's **Story map** (Story | Feature | Depends on | Data model) gives edges between story tasks in a lane.
- Every story gets a backend → frontend edge.
- Acceptance criteria are copied verbatim.
- A **feature context pack** carries the feature text, the data rows the story touches, and the stories it builds on.

Downstream edges and fix targets are rewritten to the new tasks. If the PRD has no parsable stories, or more than 60,
the feature groups stay. The `goal_coverage` gate (`g.goal`) fails if any story task did not pass and was not
explicitly deferred.

## 11. Working style
- **Three read-only reviewers** (correctness, security, maintainability) each write one verdict file. `g.review`
  needs all three to approve.
- **Adversarial ADR challenge** (`t05.adr_challenge`, playbook T05-challenge). Any `Holds: no` sends the decision
  back through `g.analyze`.
- **Decision sheets** (`templates/decision-sheet.md`): weighted criteria, scored options, "Shortcuts rejected", and
  grounding in official documentation.
- **Core rules** (`packs/core-rules.yaml`) are rendered into every prompt. `tests/test_core_rules.py` keeps them in
  sync with the constitution and the gates that enforce them.
- **Sandbox guard** (`sandbox_guard` in the guardrail pack): commands an agent may never run. They are passed to
  Claude Code as `--disallowedTools` and listed in every prompt.
- **Exit verification** (`exit_verification` in every playbook): commands that must pass before a task may finish.
