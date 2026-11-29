# Framework changelog

Changes to SpecLoom's packs (guardrails, playbooks, templates, standards, tool pins) and why. Every entry comes from a
framework proposal (Framework health page, `GET /evolution/changes.md`) or the weekly framework-health issue, and was
merged only after the benchmark showed no regression. See docs/specs/evolution.md.

## 2026-11-29 — guardrails 1.1.0
- Standards updated to OWASP Top 10:2025, CWE Top 25 (2025), OWASP ASVS 5.0.0; added OWASP API Top 10 (2023),
  OWASP LLM Top 10 (2025), NIST SSDF, SLSA v1, PCI DSS 4.0.1 (packs/standards.yaml).
- Code-analysis toolchain added to both guardrail packs: Semgrep, Bandit, OSV-Scanner, Trivy, gitleaks, Checkov,
  hadolint, CycloneDX SBOM with a licence deny list, OWASP ZAP baseline (new `g.dast.<env>` gate), Schemathesis.
  enterprise-azure uses stricter thresholds.
- T11 now writes the product's own `.github/workflows/security.yml` and `.github/dependabot.yml`; T17 scans every
  image with Trivy and stores its SBOM; T15 reviews findings below the gate threshold; T06 maps mitigations to ASVS
  5.0.0 and Top 10:2025.
- Packs carry `reviewed:` and `review_every_days:`; the framework health check flags them when overdue.
- Lesson from the first real scan of this change (Trivy supply-chain attack, CVE-2026-33634): Trivy runs from its
  pinned image instead of `aquasecurity/trivy-action`; the sandbox verifies the SHA-256 of every downloaded tool;
  `packs/standards.yaml` lists `known_bad` releases, which the framework health check never proposes and flags as
  urgent if pinned; the security steering now requires SHA-pinned CI actions and least-privilege CI tokens.
- Findings from SpecLoom's own first full scan, all fixed: shell injection via workflow inputs in benchmark.yml
  (inputs now passed through `env:`); curl piped into an interpreter in ci.yml; DDL identifiers now quoted by the
  dialect; release and API images moved to Docker CLI 29.10.1 (the 27.3.1 binary was built with Go 1.22.7: 26 Go
  standard-library CVEs, one critical) and the sandbox engine to docker:29-dind; every image applies OS security
  updates at build time; the planted test key is assembled at runtime.
