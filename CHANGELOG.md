# Changelog

All notable changes to SpecLoom. Format: [Keep a Changelog](https://keepachangelog.com/en/1.1.0/); versions:
[docs/versioning.md](docs/versioning.md). Pack-content changes are also recorded in
[docs/framework-changelog.md](docs/framework-changelog.md).

## [Unreleased]
### Added
- Change a run's AI budget: **Change** under Spend on the run page (or `POST /runs/{id}/budget`); never below what is
  spent, recorded with who, from, to and why in the ledger and the audit log. A run stopped on the budget says so.
### Fixed
- Fix loops no longer re-run every finished task downstream: those tasks are put on hold and re-run only if a file
  they read actually changed (input fingerprints); otherwise they keep their result. In a real run, two fix loops
  re-ran the whole spec phase three times and used the budget.
- Claude Code model tiers route by default (frontier → Opus, standard → Sonnet, cheap → Haiku) instead of every task
  using the CLI's default, usually the most expensive model. `CLAUDE_MODEL_<TIER>` overrides;
  `SPECLOOM_CLAUDE_TIERS=off` restores the old behaviour.
- `specloom signin` (and `specloom start`) always print a working sign-in link: after the single-use setup token is
  spent they create a fresh admin token on this computer (older local sign-in tokens are revoked). Before, a new
  browser tab after a restart left a single-user install with no way back in.
- Agents that print a very long output line (a whole document in one tool call, e.g. the UX spec or threat model)
  no longer crash the task with "Separator is not found, and chunk exceed the limit".
- Run page: a failed run says which task failed and why (its result and last errors) at the top, and clicking a
  task scrolls to its details instead of opening them off-screen below the board.
- A rejected key or expired login stops the task at once with how to fix it (Settings → Keys), instead of retrying
  three times; out-of-credit errors say so.
- Settings → Keys refuses a Claude subscription token saved as ANTHROPIC_API_KEY (and an API key saved as
  CLAUDE_CODE_OAUTH_TOKEN), and `doctor` / Settings flag such a value already set in .env.

## [0.7.0] - 2026-12-01
### Added
- Apache-2.0 licence, NOTICE, DCO sign-off check, open-core editions (EDITIONS.md), SemVer policy, docs site.
- Signed releases: Sigstore-signed images, build provenance attestations, PyPI attestations, npm provenance.
- Engine: named locks, critical-path scheduling, per-story build tasks, evidence fingerprints with exit verification,
  waits for external dependencies and review windows, node control with refusals and Deviations, core rules,
  incoming-request classifier, run metrics and retrospective, golden fixtures.
- Gates: test integrity, anti-regression, goal coverage, ledger lint, delta specs; three focused reviewers and an
  ADR challenge task.
- Existing projects: adopt in place, Git hosts and pull-request delivery, repo conventions, CODEOWNERS-based impact
  owners, code index for relevant context, multi-repo programmes with cross-repo contract checks.
- Stacks `java-spring`, `node-nestjs`; clouds AKS and EKS; Azure Pipelines and GitLab CI templates; Helm chart.
- Integrations: signed webhooks with an outbox, Jira / Azure Boards / ServiceNow sync, Slack and Teams approvals,
  OIDC sign-in (PKCE), SCIM provisioning, delegation, plugins, SonarQube.
- Operations: Vault / Azure Key Vault / AWS secret backends, provider policy, redacted prompt log, IP check,
  SIEM export, chargeback, budget-based model routing, `specloom migrate`.
- Trust: framework version stamp, upgrade report, run replay and rerun, model pinning, quality measures, harness
  parity benchmark.
- Delivery leaders: portfolio with DORA metrics, delivery board, `POST /estimate` for bids, editing spec files in the
  portal with targeted re-runs, client sign-off pack (Word), per-client Org Profiles (`extends`), Arabic portal and
  right-to-left rules for generated apps.
- Best practices as an enforced layer: practice packs (architecture, web, mobile, devops, cloud, sre, testing, AI)
  with steering, checklists, standard versions and 170+ checked rules; the `g.practices` gate with a conformance
  score in the portal and the sign-off pack; exclusions only with a reason.
- Language packs for Python, TypeScript/JavaScript, Java, Kotlin, C#, Go, Swift, Dart/Flutter, Rust, PHP, Ruby and SQL.
- Stack schema validation, support tiers (certified / community / experimental), a generated support matrix, and
  `specloom stack draft` / `POST /stacks/draft` for bring-your-own stacks.
- `g.eol`: blocks runtimes and frameworks past end of life (endoflife.date data, refreshed weekly).
- 19 new stacks (Go, Django, Kotlin, Rust, Laravel, Rails, React SPA, Nuxt, Angular, Razor, Thymeleaf, SwiftUI,
  Compose, Flutter, MAUI, serverless, event-driven, data pipelines, AI/RAG); deploy targets OpenShift, GKE, Cloud Run,
  Azure Container Apps and serverless on AWS/Azure/GCP; Jenkins and Bitbucket Pipelines templates.
- Golden projects for the certified stacks and a weekly Conformance workflow; full role guides with checklists.
- Learn from a reference system: point a request at your own (or permitted) live app or screenshots; a clean-room
  study records every screen at three widths and drafts the spec from it; `g.visual` compares the deployed build and
  lists what doesn't match (SSRF-guarded; `spec-loom[reference]`).
- Every sign-in option per coding agent: Claude subscription token, API key, Bedrock, Vertex or the Claude Code login
  on the computer; ChatGPT sign-in or API key for Codex; new experimental Gemini CLI, GitHub Copilot CLI and Cursor
  CLI adapters with their logins and tokens. `specloom doctor` and Settings show which sign-in is active.
### Security
- `SPECLOOM_AUTH` defaults to `token`; `none` needs `SPECLOOM_ALLOW_NO_AUTH=1` (no automatic admin).
- The bootstrap token is single-use: the first sign-in exchanges it for a personal admin token.
- Security headers (CSP, HSTS over HTTPS, frame denial) and rate limiting (stricter on sign-in endpoints).
- Segregation of duties on approvals; admin identities need a ledger Decision; sealed tool downloads are
  checksum-verified and scanners run from pinned images.
### Changed
- WCAG 2.2 AA replaces 2.1 and RFC 9457 replaces RFC 7807 throughout the packs.
- `enterprise-dotnet` moves to .NET 10 and Angular 21 (.NET 8 and Angular 20 reached end of life in November 2026);
  `java-spring` moves to Spring Boot 4.1.

## [0.6.0] - 2026-11-29
### Added
- pip (`spec-loom`) and npm (`npx spec-loom`) packages, release image with bundled portal.
- Multi-worker leases, multi-tenancy, prompt-injection defences, benchmark scorecard.
- Code-analysis toolchain on every product (Semgrep, Bandit, OSV-Scanner, Trivy, gitleaks, Checkov, hadolint,
  SBOM + licence policy, OWASP ZAP), SpecLoom's own security CI, framework evolution loop.
