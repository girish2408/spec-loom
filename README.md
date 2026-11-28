# SpecLoom

**Spec-driven, autonomous software delivery. Idea in, corporate-grade product out.**

SpecLoom turns an idea, a bug report or an existing (even vibe-coded) app into a tested, standards-compliant product.
It writes the specification first, freezes the contracts, then builds every platform **in parallel** using any
coding agent you choose — Claude Code, Codex, or any OpenAI-compatible model — while enforcing your company's
infrastructure, security and coding rules as automated gates.

Everything is driven from a web portal. Users never need a terminal.

> Status: **v0.1 — local-first foundation.** Runs on one machine. The cloud runner is on the roadmap.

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

## Quick start (5 minutes)

Requirements: Docker Desktop (or Docker Engine + Compose v2), 8 GB RAM.

```bash
git clone https://github.com/girish2408/spec-loom.git
cd spec-loom
cp .env.example .env        # add API keys for the harnesses you want (optional for a demo)
docker compose up --build
```

Open **http://localhost:3000**. That is the last command you need.

1. Read **Overview** and **Learn** in the portal (2 minutes).
2. Click **Start a project**, pick a door, fill in the form.
3. Leave the harness on **Simulated** for your first run — it shows the whole workflow without spending tokens.
4. Watch the live board, approve the gates, open the generated product folder.

Generated products are written to `../SpecLoomProjects/` — a folder **next to** the framework, never inside it
(configurable via `SPECLOOM_WORKSPACE_HOST`). To adopt an existing app, put it in `../SpecLoomSources/`
(`SPECLOOM_SOURCES_HOST`) or give a Git URL.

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

## Repository layout

```text
spec-loom/
├── apps/
│   ├── api/                 # FastAPI: projects, runs, live events, approvals; graph compiler; parallel runner
│   └── web/                 # Next.js portal: overview, learn, intake wizard, live board, settings
├── packs/
│   ├── stacks/              # company standard stacks (web, mobile, backend presets)
│   ├── guardrails/          # infra + security rule packs (default-secure, enterprise-azure)
│   └── org-profiles/        # per-company profile: approvals, standards, budgets
├── docs/specs/              # NLSpecs — the source of truth for SpecLoom itself
├── docker-compose.yml
└── .github/workflows/ci.yml
```

## Supported harnesses

| Harness | How it runs | Needs |
|---|---|---|
| Simulated | Built-in, deterministic demo output | Nothing |
| Claude Code | `claude -p` headless, inside the product folder | `ANTHROPIC_API_KEY` |
| Codex | `codex exec` in workspace-write sandbox | `OPENAI_API_KEY` |
| Generic | Built-in tool loop over any OpenAI-compatible endpoint (Azure OpenAI, Ollama, Phi, etc.) | `GENERIC_BASE_URL`, `GENERIC_API_KEY`, `GENERIC_MODEL` |

## Roadmap

| Milestone | Scope | Status |
|---|---|---|
| M1 | Spec engine, intake wizard, three doors | ✅ v0.1 |
| M2 | Graph compiler + parallel runner + resume | ✅ v0.1 |
| M3 | Gates, guardrail packs, Org Profile | ✅ v0.1 (policy gates basic) |
| M4 | Multi-harness conformance suite, mobile lane hardening | 🔜 |
| M5 | Cloud packs (local, Railway, Azure, AWS, GCP), deploy + live verification | ✅ v0.2 (untested against real clouds) |
| M6 | Per-task Docker sandboxes, worker split, cloud runner | 🔜 |
| M7 | SSO, RBAC, Jira/ServiceNow intake, multi-tenant | 🔜 |

## Security

See [SECURITY.md](SECURITY.md). API keys live only in `.env` on your machine; they are never stored in the database
or written into generated products.

## Contributing

See [CONTRIBUTING.md](CONTRIBUTING.md). SpecLoom is built spec-first: change the spec in `docs/specs/` before the code.
