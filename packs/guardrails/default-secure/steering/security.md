# Security steering (default pack)

Standards: OWASP Top 10:2025, CWE Top 25 (2025), OWASP ASVS 5.0.0 Level 1 (Level 2 for anything handling money,
health or identity data), OWASP API Security Top 10 (2023), OWASP Top 10 for LLM Applications (2025) when the product
uses AI, NIST SSDF (SP 800-218) for how you build. Map every control you implement to one of these in the threat model.

## Code
- Validate all input at the API boundary (schema validation: types, ranges, lengths, allow-lists; reject unknown
  fields); encode all output for its context.
- Parameterised queries only; no string-built SQL, shell commands or file paths from user input.
- Authorisation on every operation, checked on the server against the resource's owner (A01 Broken Access Control,
  CWE-862 Missing Authorization). Deny by default.
- Handle errors without leaking stack traces or internals; fail closed (A10 Mishandling of Exceptional Conditions).
- Use the platform's crypto (TLS ≥ 1.2, Argon2id/bcrypt for passwords, AES-GCM); never invent crypto or log secrets.
- No secrets in code, config files or images: environment variables injected from the vault only; ship a
  `.env.example` with placeholder values.
- Set secure headers on web responses (CSP, HSTS, X-Content-Type-Options, frame-ancestors).
- Databases are never exposed publicly; access only from the application network.
- Never log tokens, passwords or personal data; log security events (sign-in, permission denied, admin actions).

## Supply chain (A03 Software Supply Chain Failures)
- Pin dependencies with lockfiles; use maintained packages only; no unreviewed install scripts.
- Pin base images by version; run containers as non-root, read-only where possible.
- Pin third-party CI actions to a full commit SHA, not a tag, and verify the checksum of every binary you download.
  Tags can be moved: in March 2026 attackers rewrote 76 of 77 trivy-action tags to steal CI secrets (CVE-2026-33634).
- Give CI jobs the least token permissions they need (`permissions:` per job); never expose secrets to pull requests
  from forks.
- The product's CI runs the same code analysis as SpecLoom's gate (see the infra-as-code playbook) and produces an
  SBOM for every release.

## What the gates run on your code (fix findings before they ask)
| Kind | Tools | Fails on |
|---|---|---|
| Static analysis (SAST) | Semgrep (OWASP Top 10, CWE Top 25, language rules), Bandit for Python | error / medium |
| Vulnerable dependencies (SCA) | OSV-Scanner, Trivy | high |
| Secrets | gitleaks (files + git history) | any |
| Infrastructure + Dockerfiles | Checkov, hadolint, Trivy misconfiguration | high / error |
| Licences + SBOM | syft (CycloneDX) + the pack's denied licences | any denied licence |
| Running app (DAST) | OWASP ZAP baseline on the first environment | high |
| API | Schemathesis against the frozen contract | any contract violation |

Reports land in docs/security/ (code-analysis.md plus SARIF files).
