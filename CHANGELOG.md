# Changelog

All notable changes to SpecLoom. Format: [Keep a Changelog](https://keepachangelog.com/en/1.1.0/); versions:
[docs/versioning.md](docs/versioning.md). Pack-content changes are also recorded in
[docs/framework-changelog.md](docs/framework-changelog.md).

## [Unreleased]
### Added
- Apache-2.0 licence, NOTICE, DCO sign-off check, open-core editions (EDITIONS.md), SemVer policy, docs site.
- Signed releases: Sigstore-signed images, build provenance attestations, PyPI attestations, npm provenance.
### Security
- `SPECLOOM_AUTH` defaults to `token`; `none` needs `SPECLOOM_ALLOW_NO_AUTH=1` (no automatic admin).
- The bootstrap token is single-use: the first sign-in exchanges it for a personal admin token.
- Security headers (CSP, HSTS over HTTPS, frame denial) and rate limiting (stricter on sign-in endpoints).

## [0.6.0] - 2026-11-29
### Added
- pip (`spec-loom`) and npm (`npx spec-loom`) packages, release image with bundled portal.
- Multi-worker leases, multi-tenancy, prompt-injection defences, benchmark scorecard.
- Code-analysis toolchain on every product (Semgrep, Bandit, OSV-Scanner, Trivy, gitleaks, Checkov, hadolint,
  SBOM + licence policy, OWASP ZAP), SpecLoom's own security CI, framework evolution loop.
