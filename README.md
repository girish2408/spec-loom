# SpecLoom

**Spec-driven, autonomous software delivery. Idea in, corporate-grade product out.**

SpecLoom turns an idea, a bug report or an existing (even vibe-coded) app into a tested, standards-compliant product.
It writes the specification first, freezes the contracts, then builds every platform **in parallel** using any
coding agent you choose — Claude Code, Codex, or any OpenAI-compatible model — while enforcing your company's
infrastructure, security and coding rules as automated gates.

Everything is driven from a web portal. Users never need a terminal.

> Status: **v0.7 — enterprise preview.** Install from the [latest release](https://github.com/girish2408/spec-loom/releases/latest)
> in three commands (see [Get started](#get-started-10-minutes)). Separate control
> and execution planes, SpecLoom's own sandbox engine (no host Docker socket), sealed keys, SSO/roles, several
> companies per install, several workers with fail-over, audit log and ledger, environments with promotion, rollback
> and destroy, prompt-injection defences, and a scored benchmark. Not yet proven with real models at scale —
> run `benchmarks/run.py` against your own ideas.

---

## Screens

| Overview with workflow tour | Review & launch | Live board with approvals |
|---|---|---|
| ![Overview](docs/images/overview.png) | ![Review](docs/images/review.png) | ![Live board](docs/images/live-board.png) |

## Why SpecLoom

| Problem | What SpecLoom does |
|---|---|
| AI coding agents guess when requirements are vague | **Clarify first** — unknowns become questions or logged assumptions |
| Agents work one task at a time | **Parallel waves** — contracts freeze early, then web, mobile, backend and infra build at the same time |
| Every company has different rules | **Org Profile** — approval chain, security standards, stack, clouds, budgets — each rule maps to a gate |
| Locked into one AI vendor | **Harness Adapter Layer** — swap the coding agent per task |
| Vibe-coded MVPs are not enterprise-ready | **Adopt mode** — reverse-spec the app, lock behaviour with tests, migrate it to the company standard stack |
| Generated code is tangled with the tool | **Output isolation** — every product is its own Git repo with zero SpecLoom code in it |
| Scope creeps after sign-off; teams repeat the same mistakes | **Governance** — approved requirements are baselined; every change is a numbered CR; every decision goes in a hash-chained ledger; every loop and review comment becomes a lesson applied to future projects ([governance.md](docs/specs/governance.md)) |
| The cloud isn't chosen yet, but architecture depends on it | **Cloud decided later** — build portable on this computer (only building blocks every candidate cloud offers, cloud code only in adapters, cost compared per cloud), then one "Move to cloud" change request ([portability.md](docs/specs/portability.md)) |
| Instructions are hidden in code | **Playbooks** — every task, document template, role and review checklist is markdown in `packs/` |
| Real companies have existing repos, tools and identity | **Enterprise fit** — adopt a repo in place and deliver as pull requests, multi-repo programmes, Jira / Azure Boards / ServiceNow, Slack / Teams approvals, OIDC + SCIM, Vault / Key Vault, SIEM export, Helm ([integrations.md](docs/specs/integrations.md), [repos.md](docs/specs/repos.md)) |
| "Can we trust what the AI produced?" | **Trust** — framework version stamp, replay of every task (model, prompt hash, playbook version, evidence), model pinning, quality trends, harness parity ([trust.md](docs/specs/trust.md)) |
| "Best practices" are usually just advice | **Enforced practices** — practice packs (architecture, web, mobile, DevOps, cloud, SRE, testing, AI) whose every rule is checked by a gate, a conformance score in the sign-off pack, 23 stacks in 12 languages with support tiers, end-of-life blocking ([practices.md](docs/specs/practices.md), [support matrix](docs/guide/support-matrix.md)) |
| Delivery leaders need numbers, not logs | **Portfolio** — DORA metrics and cost per product, delivery board, estimates for bids, a Word sign-off pack for the client ([delivery.md](docs/specs/delivery.md)) |

## Idea in → live product out

Give SpecLoom **an idea and a deployment target** (This computer, Railway, Azure, AWS, Google Cloud). Optionally paste
or upload your **infra & security guidelines**; otherwise your Org Profile's default guardrail pack applies.

1. **T00** turns your guidelines into an enforceable checklist (`docs/spec/guardrails.yaml`).
2. **T01–T16** specify, contract, build (in parallel), review and test the product. Every task loops do → check → fix.
3. **T11** writes infrastructure code for your cloud; a gate checks regions, forbidden services and required tags.
4. **T17** deploys (after the infra team's approval if your rules require it). Gates confirm the cloud resources exist
   and every URL answers.
5. **T18** runs smoke, scalability and latency tests against the live URL. **T19** writes traceability and release notes.

A real run is refused up front if the chosen cloud's credentials or CLI are missing; **Settings** shows what to add.

## Three ways in

| Door | You give | You get |
|---|---|---|
| **A · New idea** | A description of what you want | New repo, specs, code, tests, CI, local deploy |
| **B · Change request** | A bug or feature for a SpecLoom-built product | A branch with the fix, regression tests and a new spec version; auto-merged when all tests pass |
| **C · Adopt existing app** | A local folder or Git URL | A new folder with the app migrated to your company standard stack; original untouched |

## Get started (10 minutes)

**You need:** Python 3.11+, [Docker Desktop](https://www.docker.com/products/docker-desktop/) running, and one coding
agent you can sign in to (Claude, ChatGPT/Codex, Gemini, GitHub Copilot or Cursor). On Windows, use WSL (Ubuntu).

**1. Install** (Mac, Linux or WSL terminal):

```bash
python3 -m venv ~/specloom-env && source ~/specloom-env/bin/activate
pip install "https://github.com/girish2408/spec-loom/releases/download/v0.7.0/spec_loom-0.7.0-py3-none-any.whl"
```

Newer versions are on the [Releases page](https://github.com/girish2408/spec-loom/releases). Once SpecLoom is on
PyPI this becomes `pipx install spec-loom`.

**2. Set up and start:**

```bash
specloom init      # once: folders, keys, and the sandbox image the agents run in (a few minutes)
specloom start     # portal + API + worker on http://localhost:8000
```

`start` prints a one-time sign-in link. Open it, and you are the admin. Next time, run
`source ~/specloom-env/bin/activate && specloom start`; `specloom signin` prints a fresh link.

**3. Sign in a coding agent.** Any one of these is enough. Add tokens in the portal under **Settings → Keys**, where
they are encrypted so that only the worker can read them:

| If you have… | Do this |
|---|---|
| A Claude plan (Pro, Max, Team, Enterprise) | Run `claude setup-token` and add the token as `CLAUDE_CODE_OAUTH_TOKEN` |
| An Anthropic API key | Add it as `ANTHROPIC_API_KEY` |
| ChatGPT or an OpenAI key | Add `OPENAI_API_KEY`, or run `codex login` on this computer (local agents) |
| Google Gemini | Add `GEMINI_API_KEY`, or run `gemini` → Login with Google (local agents) |
| GitHub Copilot | Add `COPILOT_GITHUB_TOKEN` (fine-grained PAT with *Copilot Requests*) |
| Cursor | Add `CURSOR_API_KEY` |
| Bedrock, Vertex, Azure OpenAI, OpenRouter, Ollama | See [Agent sign-in](docs/specs/signin.md) |

**Settings → Coding agents** and `specloom doctor` show which sign-in is active. No agent yet? Choose the
**Simulated** harness for a free walk-through: it runs every step and check, but writes no app code.

## Your first project

1. **Start a project → New product**, and fill in:
   - **Name** and **description:** what the product is for, in plain words.
   - **Features:** one line each.
   - **Platforms:** web, API, iOS, Android.
   - **Stack:** for example *Standard* (Next.js + FastAPI), or any [supported stack](docs/guide/support-matrix.md).
   - **AI harness:** the agent you signed in.
   - **Deploy to:** *This computer*.
   - **Autonomy:**
     - **L3:** runs on its own; good for a first try.
     - **L2:** stops for your approvals.
2. **Optional: learn from an existing system.** Give the address of an app you own, and tick the permission box.
   SpecLoom studies its screens, drafts the spec from them, and after deploying checks that the new app matches
   ([how it works](docs/specs/reference.md)).
3. Click **Review → Launch**, and watch the run page. It shows every task, the agent's live log, and each check
   (tests, security scans, best practices, end-of-life). A failed check sends the work back to be fixed, up to 3
   times.
4. **Approve** when asked (at L2). The release must be approved by someone *other* than the person who started the
   run (segregation of duties). Add a second person in **Settings → Access tokens** with the `release-manager` role.
5. **When it finishes:**
   - The run page shows the app's local address; open it.
   - The code, specs and reports are in `~/SpecLoomProjects/<name>`, with every step as a git commit.
   - **⤓ Sign-off pack (Word)** gives you the scope, test evidence, best-practice score, security, approvals and
     open items, ready for a client or a steering committee.

## Working with SpecLoom day to day

| You want to… | Do this |
|---|---|
| Fix a bug or add a feature | **Start a project → Change request**, pick the product. You get a branch with the change, regression tests and an updated spec, merged when every check passes (or after approval at L2). |
| Bring in an app you already have | **Start a project → Adopt existing app** with a Git URL or a folder in `~/SpecLoomSources`. Choose *in place* (changes delivered as pull requests) or *modernize* (migrated to your standard stack). |
| Edit a spec without re-running everything | Open the run → **Files** → a file under `docs/spec/` → **Edit**. Only the tasks that depend on it re-run. |
| See how products are doing | **Portfolio** (DORA metrics and cost per product), the delivery board, `GET /quality?product=`. |
| Price a bid | `POST /estimate` with the same fields as a project: tasks, calendar days, AI cost range, human review hours. |
| Set company rules | **Org Profile** (approvals, standards, languages, models), guardrail packs, practice packs. Every rule here is checked, and it shows in the sign-off pack. |
| Use your own stack | `specloom stack draft --describe "Go chi API with a React SPA"` (or `--repo path`) writes a draft stack pack to finish and validate. |
| Check a folder against the practices | `specloom practices <folder> --stack <id>` |
| Diagnose setup | `specloom doctor` |

Generated products are written to `~/SpecLoomProjects/`, never inside the framework. To adopt an app, put it in
`~/SpecLoomSources/` or give a Git URL.

## Other ways to run

| | Command | Use it for |
|---|---|---|
| **Docker Compose from source** | `git clone https://github.com/girish2408/spec-loom.git && cd spec-loom && cp .env.example .env && docker compose up --build` | Teams and contributors: PostgreSQL, portal, API, workers and SpecLoom's own sandbox engine. The portal is on http://localhost:3000; sign in with the bootstrap token from `.env`. |
| **npx** (after the npm release) | `npx spec-loom up` | The published images, with no Python |
| **Build the wheel yourself** | `scripts/build_python_package.sh && pip install apps/api/dist/*.whl` | Testing unreleased changes |

For a team setup:

- **Company SSO:** `docker compose --profile sso up` with `SPECLOOM_AUTH=proxy`, or OIDC + SCIM
  ([integrations](docs/specs/integrations.md)).
- **Several companies on one install:** `SPECLOOM_TENANCY=multi`.
- **More workers:** `docker compose up --scale worker=3`. Runs move to another worker if one stops.
- **Kubernetes:** the Helm chart in `deploy/helm/spec-loom`.

## How it works

```text
Idea / change / repo
   └─► W0 Clarify ─► W1 Discovery (parallel) ─► Analyze gate ─► W2 Contracts (parallel) ─► Contract freeze
          ─► W3 Build: features × lanes (parallel) ─► W4 Integrate (parallel) ─► Release gate
          ─► W5 Deploy ─► W6 Converge ─► Delivered
```

When a gate fails (tests, security scan, spec check, smoke test), the **converge loop** sends the exact failure
back to the tasks that can fix it and re-runs them — up to 3 times — before the run stops.

See [docs/specs/architecture.md](docs/specs/architecture.md) for the full design.

## Architecture at a glance

```text
Browser ─► [SSO proxy] ─► Portal ─► API (control plane: roles, audit, commands; no keys, no code execution)
                                      │
                                   Postgres
                                      │
                       Worker (execution plane) ── one sandbox container per task, only the keys it needs
                                      │
                    Product repo (own folder, worktree per task) ─► staging ─► [promotion review] ─► production
```

Details: [docs/specs/enterprise.md](docs/specs/enterprise.md) · [SECURITY.md](SECURITY.md) ·
[benchmarks/](benchmarks/README.md)

## Repository layout

```text
spec-loom/
├── apps/
│   ├── api/                 # FastAPI control plane + worker (python -m specloom.worker); graph compiler, runner, gates
│   ├── sandbox/             # task sandbox image: coding agents, OpenTofu, k6, Checkov, Schemathesis, cloud CLIs
│   └── web/                 # Next.js portal: overview, learn, wizard, live board, reviews, settings, audit
├── packs/
│   ├── stacks/              # company standard stacks (web, mobile, backend presets)
│   ├── guardrails/          # infra + security rule packs (default-secure, enterprise-azure)
│   ├── org-profiles/        # per-company profile: approvals, roles, environments, standards, budgets
│   ├── clouds/              # deployment targets: local, Railway, Azure, AWS, GCP
│   ├── portability/         # building blocks every cloud offers, for "cloud decided later"
│   ├── playbooks/           # one markdown playbook per task (T00–T19, change, adopt, ops): steps + definition of done
│   ├── templates/           # skeletons for every document a product gets (BRD, NFR, PRD, ADR, runbook, …)
│   ├── roles/               # the persona each agent role takes
│   └── review-guides/       # what a human checks at each approval
├── benchmarks/              # 20 reference ideas + runner + report
├── docs/specs/              # NLSpecs — the source of truth for SpecLoom itself
├── docker-compose.yml
└── .github/workflows/ci.yml
```

## Supported harnesses

| Harness | How it runs | Sign in with |
|---|---|---|
| Simulated | Built-in demo: every step and check, no app code | Nothing |
| Claude Code | `claude -p` headless, inside the product folder | Claude plan token · API key · Bedrock · Vertex · local login |
| Codex | `codex exec` in workspace-write sandbox | ChatGPT sign-in · OpenAI API key |
| Gemini CLI *(experimental)* | `gemini -p` headless | Google login · Gemini API key · Vertex AI |
| GitHub Copilot CLI *(experimental)* | `copilot -p` with the sandbox guard as deny rules | Copilot token · `copilot login` |
| Cursor CLI *(experimental)* | `agent -p --force` | Cursor API key · `agent login` |
| Generic | Built-in tool loop over any OpenAI-compatible endpoint (Azure OpenAI, OpenRouter, Ollama…) | `GENERIC_BASE_URL`, `GENERIC_API_KEY`, `GENERIC_MODEL` |

Experimental adapters were built from each vendor's documented headless mode, and are promoted once they pass the
harness-parity benchmark. All options: [docs/specs/signin.md](docs/specs/signin.md).

## Roadmap

| Milestone | Scope | Status |
|---|---|---|
| M1 | Spec engine, intake wizard, three doors | ✅ v0.1 |
| M2 | Graph compiler + parallel runner + resume | ✅ v0.1 |
| M3 | Gates, guardrail packs, Org Profile | ✅ v0.1 (policy gates basic) |
| M4 | Harness parity benchmark, model pinning; mobile lane hardening | ✅ parity / 🔜 mobile |
| M5 | Cloud packs (local, Railway, Azure, AWS, GCP), deploy + live verification | ✅ v0.2 (untested against real clouds) |
| M6 | Per-task sandboxes, worker split, worktrees, durable resume | ✅ v0.3 |
| M7 | SSO/roles, audit chain, reviews with request-changes, environments, rollback/destroy, metrics, benchmark | ✅ v0.3 |
| M7b | Markdown playbooks; requirements baseline, change requests, product ledger, lessons-learnt library | ✅ v0.4 |
| M7c | Cloud decided later: portability catalogue, portability gate, "Move to cloud" change request | ✅ v0.5 |
| M7d | Install anywhere (pip + npm), sealed keys, isolated sandbox engine, tenants, worker fail-over, injection defences | ✅ v0.6 |
| M8 | Enterprise: existing repos + PR delivery, programmes, integrations, OIDC/SCIM, secret backends, SIEM, Helm, trust and delivery-leader views | ✅ Unreleased |
| M9 | Real-cloud benchmark results, hosted control plane + customer-side workers | 🔜 |

## Security

See [SECURITY.md](SECURITY.md): trust boundaries, sandboxing, credential scoping, identity, audit and the residual
risks to plan for.

**Code analysis on every product** — the security gate runs Semgrep, Bandit, OSV-Scanner, Trivy, gitleaks, Checkov,
hadolint and a CycloneDX SBOM with a licence policy; the first environment gets an OWASP ZAP scan. Thresholds live in
the guardrail pack; commercial tools (Checkmarx, Veracode, Snyk, SonarQube…) plug in as `custom` entries. Run the same
scan on any folder with `specloom scan <folder>`. SpecLoom's own repository runs CodeQL plus the same tools in
[.github/workflows/security.yml](.github/workflows/security.yml).

## Keeping current and learning

Packs carry review dates against [packs/standards.yaml](packs/standards.yaml) (OWASP Top 10:2025, CWE Top 25 2025,
ASVS 5.0.0 …). Lessons that keep coming back, gates that keep failing and requirements that keep changing become
**framework proposals** on the Framework health page; accepted ones ship as pull requests that must not regress the
benchmark. A weekly workflow checks tool releases and review dates. See [docs/specs/evolution.md](docs/specs/evolution.md).

## Contributing

See [CONTRIBUTING.md](CONTRIBUTING.md). SpecLoom is built spec-first: change the spec in `docs/specs/` before the code.

## Licence

Apache-2.0 — see [LICENSE](LICENSE) and [NOTICE](NOTICE). Contributions need a DCO sign-off
([CONTRIBUTING.md](CONTRIBUTING.md)). Community vs Enterprise: [EDITIONS.md](EDITIONS.md). Docs site: built from
`docs/` with `mkdocs build` and published to GitHub Pages.
