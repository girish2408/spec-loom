# SpecLoom — Cloud decided later (portable mode) (v0.5)

Goal: build and run the product on this computer now, choose the cloud later, and make that later move a small,
governed change request instead of a rewrite.

## 1. Intake
- `cloud_decision`: `decided` (default) or `deferred`.
- `cloud_candidates`: the clouds still being considered (`azure`, `aws`, `gcp`, `railway`); empty means all four.
- `deferred` requires `deploy_target: local` — the product runs on this computer until a cloud is chosen.
- If the guardrail pack fixes a provider (for example `enterprise-azure` → `azure`), the candidates are that provider.

## 2. Architecture rule
Decide everything that does not depend on the cloud now; make the cloud decision cheap later.

1. Only building blocks from the **portability catalogue** (`packs/portability/catalogue.yaml`): each capability
   has a portable "now" choice that runs in Docker and a managed equivalent on every candidate cloud.
2. Capabilities marked `adapter: true` (files, queues, messaging) are called through an interface; the local adapter
   ships now, one adapter per cloud is added when the cloud is chosen.
3. Cloud-specific code (SDK imports) is allowed only under `adapter_paths` (`**/adapters/**`, `infra/**`,
   `deploy/**`, `.github/**`).
4. Proprietary services with no equivalent on the other candidates are not used.
5. Company guidelines still apply: a service must be allowed by both the catalogue and the guardrails.

## 3. Graph changes when deferred (new and adopt doors)
| Task | Extra in deferred mode |
|---|---|
| T05 architecture | Portability table, `## Portability` section, ADR "Cloud decision deferred" |
| T07 infra plan | Cloud-neutral resources plus `## Cloud comparison`: the same resources mapped to every candidate with a monthly cost each |
| T11 infra code | Docker Compose with the catalogue's "now" services; no cloud IaC yet |
| Build lanes | The portability rules and the adapter interfaces |
| `g.portable` | Fails when a cloud SDK is imported outside adapter paths; sends the build tasks back |

The ledger gets an open decision `DEC-nnn` "Cloud decision deferred (candidates …)" when the project is created.

## 4. Move to cloud (change request type `replatform`)
Door B with `change_type: replatform` and `deploy_target` = the chosen cloud. It is a CR like any other
(governance.md §2) and runs:

1. `g.baseline_intact`
2. `rp.infra` (T07): the infra plan for the chosen cloud (resources, environments, cost, guardrail compliance)
3. `a.replatform`: approve the move (plan + cost) before anything is written — Org Profile gate `change_request`
4. In parallel: `rp.iac` (T11) cloud infrastructure code and CI; `rp.adapters` (playbook `RP-adapters`) the
   cloud adapters for every `adapter: true` capability, selected by configuration
5. `g.infra_policy`, `g.portable`, `g.tests`, `g.security`, `a.merge`, `g.merge`
6. The release tail for the chosen cloud: provisioning approval (request-file mode), deploy per environment,
   resources exist, live URLs, contract tests, performance tests, promotion approvals
7. `g.done`: re-baseline under the CR id; the ledger records "Cloud decision: <cloud>" as decided

Features, data model and APIs do not change in a replatform; if they must, that is a separate feature CR.
