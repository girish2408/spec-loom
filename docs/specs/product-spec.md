# SpecLoom — Product Specification (v0.1)

## 1. Purpose
Let a person with no terminal skills turn an idea, a change request, or an existing app into a tested,
standards-compliant product, built by AI coding agents under the rules of their organization.

## 2. Users
| Persona | Goal |
|---|---|
| Requester (product owner, founder, BA) | Describe what they need, answer questions, approve gates |
| Approver (architect, security lead) | Sign the gates the Org Profile assigns to them |
| Platform admin | Configure Org Profile, guardrail packs, stacks, harnesses, budgets |

v0.1 is single-user and local; roles are modelled in the data but not enforced.

## 3. The three doors
### A — New idea
Input: name, description, platforms (web, ios, android, api, desktop), stack preset, features (optional, one per
line), budget, autonomy level, harness. Output: new folder `<workspace>/<slug>/` as its own Git repo.

### B — Change request
Input: target product (a SpecLoom-built product folder or Git URL), type (bug | feature), description, affected
platforms. Behaviour: create branch `change/<id>-<slug>`, reproduce with a failing test, write a spec delta,
fix only the affected lanes, run the full test suite. **Small bugs auto-merge when the full suite passes**;
features follow the Org Profile approval chain.

### C — Adopt existing app
Input: source as local folder path or Git URL, target stack from the Org Profile. Behaviour: read source read-only,
assess it, reverse-spec it, write characterization tests, plan the gaps, migrate to the **company standard stack**
into a **new folder** `<workspace>/<slug>-adopted/`, re-score, produce an evidence pack. After adoption, all changes
use door B.

## 4. Autonomy levels
| Level | Human approves |
|---|---|
| L1 | Every wave |
| L2 (default) | Analyze gate and release gate only |
| L3 | Nothing inside budget; failures still stop the run |

## 5. Web experience (no terminal)
1. **Overview** — what SpecLoom is, animated workflow, the three doors.
2. **Learn** — step-by-step guide, glossary, FAQ, first-run tutorial.
3. **Start a project** — wizard: choose door → details → review & launch.
4. **Projects** — list of products and their runs.
5. **Live run board** — waves as columns, lanes as rows, node status (pending, ready, running, waiting, passed,
   failed, skipped), live event log, cost meter, approvals inbox, pause/resume/cancel, graph export (DOT).
6. **Delivered** — product folder path, generated spec files, reports.
7. **Settings** — workspace root, max parallel tasks, harness availability (keys are read from `.env`, never entered
   in the UI).
8. **Org Profile** — active profile, guardrail packs and stack presets.

## 6. Non-functional requirements
| Area | Requirement |
|---|---|
| Durability | Run state persisted after every node transition; an interrupted run can be resumed |
| Live updates | Events visible in the portal within 2 s |
| Parallelism | Configurable `max_parallel` (default 4); lanes with disjoint `owns` globs run concurrently |
| Isolation | Product folder must resolve outside the SpecLoom source tree; enforced in code |
| Security | No secrets in DB, logs or products; CORS limited to the portal origin |
| Observability | Every node records start, end, attempts, harness, cost, summary |
| Portability | `docker compose up` on macOS, Linux, Windows (WSL2) |

## 7. Out of scope for v0.1
Remote cloud deploy, per-task container sandboxes, SSO/RBAC enforcement, Jira/ServiceNow intake, billing,
multi-tenancy.

## 8. End-to-end delivery (v0.2)
The minimum a requester gives is **an idea and a deployment target**. Everything else has a default.

| Input | Required | Default |
|---|---|---|
| Idea (name + description) | yes | — |
| Deployment target: `local`, `railway`, `azure`, `aws`, `gcp` | yes | `local` |
| Region | no | the cloud pack's default region, or the first region your guidelines allow |
| Your infra & security guidelines (paste or upload .md/.txt) | no | the Org Profile's guardrail pack |
| Platforms, features, stack, autonomy, harness, budget | no | Org Profile defaults |

Rules:
1. **Guidelines become gates.** When guidelines are given, task **T00** turns them into `docs/spec/guardrails.md`
   (human-readable) and `docs/spec/guardrails.yaml` (allowed regions, allowed/forbidden services, required tags,
   security controls). The raw guidelines are also given to every agent. The `infra_policy` gate checks infra code
   against `guardrails.yaml` and sends violations back to the infra tasks.
2. **Readiness before launch.** A run that deploys to a cloud with a real harness is refused at creation if the
   cloud's credentials or CLI are missing, with the exact variables to set.
3. **Real deployment.** T17 deploys with the cloud pack's method and writes `deploy/outputs.json`
   (`web_url`, `api_url`, `resources`). Gates then verify: the cloud resources exist (`infra_verify`), every URL
   answers (`live_health`), and T18's k6 thresholds pass against the live URL (`perf`).
4. **Provisioning by an infra team.** If the guardrail pack says `provisioning.mode: request-file`, T11 writes the
   infra request, the run waits for the infra team's approval, then `infra_verify` confirms the resources exist
   before deploying.
5. **Delivered = live.** The run board shows the live URLs, mobile build links (when an Expo token is set) and the
   resources created.

## 9. Autonomy level L0
L0 inserts a human sign-off after **every** agent task (strictest; matches fully supervised delivery). L1–L3 as in §4.
