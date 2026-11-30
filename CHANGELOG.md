# Changelog

All notable changes to SpecLoom. Format: [Keep a Changelog](https://keepachangelog.com/en/1.1.0/); versions:
[docs/versioning.md](docs/versioning.md). Pack-content changes are also recorded in
[docs/framework-changelog.md](docs/framework-changelog.md).

## [Unreleased]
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
### Security
- `SPECLOOM_AUTH` defaults to `token`; `none` needs `SPECLOOM_ALLOW_NO_AUTH=1` (no automatic admin).
- The bootstrap token is single-use: the first sign-in exchanges it for a personal admin token.
- Security headers (CSP, HSTS over HTTPS, frame denial) and rate limiting (stricter on sign-in endpoints).
- Segregation of duties on approvals; admin identities need a ledger Decision; sealed tool downloads are
  checksum-verified and scanners run from pinned images.

## [0.6.0] - 2026-11-29
### Added
- pip (`spec-loom`) and npm (`npx spec-loom`) packages, release image with bundled portal.
- Multi-worker leases, multi-tenancy, prompt-injection defences, benchmark scorecard.
- Code-analysis toolchain on every product (Semgrep, Bandit, OSV-Scanner, Trivy, gitleaks, Checkov, hadolint,
  SBOM + licence policy, OWASP ZAP), SpecLoom's own security CI, framework evolution loop.
