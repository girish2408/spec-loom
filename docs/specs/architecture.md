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

The runner executes inside the API process in v0.1. It is written against a `RunStore` and `HarnessAdapter`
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
- **new**: W0 clarify → W1 {prd, ux, architecture, threat model, infra plan} → approval analyze → W2 {api contract,
  data schema, design tokens, iac skeleton} → gate contract freeze → W3 build per lane × feature → W4 {e2e, perf,
  security, accessibility} → approval release → W5 deploy (local compose) → W6 converge.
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
