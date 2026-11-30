# Security Policy

## Reporting a vulnerability
Please do not open a public issue. Use GitHub's private vulnerability reporting on this repository. You will get an
acknowledgement within 3 business days.

## Security model (v0.6) — see docs/specs/enterprise.md

| Area | Control |
|---|---|
| Trust boundaries | The **API** (control plane) holds no model or cloud credentials, has no Docker socket and never runs generated code. The **worker** (execution plane) runs tasks. |
| Task isolation | `SPECLOOM_SANDBOX=docker`: every agent task and every gate command runs in its own container — non-root, `--cap-drop ALL`, `no-new-privileges`, read-only root, tmpfs scratch, CPU/memory/PID limits, wall-clock timeout. |
| Credential scoping | Builders get only their model key; only deploy and cloud-verification tasks get the deploy identity (`DEPLOY_*` preferred); test, lint, k6, Checkov and Schemathesis commands get no secrets. Secret values are passed via the Docker client's environment, never on a command line. |
| Isolation of work | Each task works in its own Git worktree; only its owned paths are merged; anything else is dropped. |
| Identity | `SPECLOOM_AUTH=token` (hashed personal access tokens with roles) or `proxy` (company SSO through oauth2-proxy; forwarded identity headers are trusted only from `SPECLOOM_TRUSTED_PROXY`). Every approval checks the approver role. |
| Audit | Every state-changing action is appended to a hash-chained audit log; `GET /audit/verify` detects any edit. |
| Secrets in code | Product repos ignore `*.tfstate*`, `.terraform/`, `*.tfvars`, `.env*`; the security gate fails if any is tracked, plus policy rules and gitleaks (files and history). |
| Code analysis (products) | Security gate: Semgrep (OWASP Top 10, CWE Top 25), Bandit, OSV-Scanner, Trivy (deps, misconfig, secrets), hadolint, CycloneDX SBOM + licence deny list. DAST: OWASP ZAP baseline on the first environment. Images scanned with Trivy at deploy. Missing tools fail closed. Reports in the product's `docs/security/`. |
| Code analysis (SpecLoom itself) | `.github/workflows/security.yml`: CodeQL (Python, TypeScript, Actions), Semgrep, Bandit, pip-audit, npm audit, gitleaks, OSV-Scanner, Trivy (filesystem + release image), hadolint, OpenSSF Scorecard; CycloneDX SBOM attached to each release; Dependabot weekly. |
| Staying current | Packs and `packs/standards.yaml` carry review dates; a weekly workflow checks them and the pinned tool versions (docs/specs/evolution.md). |
| Model data residency | Claude via Amazon Bedrock or Google Vertex AI; Azure OpenAI and other OpenAI-compatible endpoints via the generic harness. |
| Network | All published ports bind to `127.0.0.1`; the database is not published. CORS is limited to the portal origin. |

## Residual risks you should know
- **Docker compose:** sandboxes run on SpecLoom's own engine (`sandbox-engine`, Docker-in-Docker). The host's Docker
  socket is mounted nowhere, so a compromised worker or agent cannot reach this machine's containers, images or files
  beyond the product and source folders. The engine container itself is privileged: a container escape *plus* an
  engine escape would be needed to reach the host. Add gVisor to the engine and set `SPECLOOM_SANDBOX_RUNTIME=runsc`
  for a user-space kernel, or run the stack on a dedicated VM for production.
- **pip install (`specloom start`):** sandboxes run on this machine's Docker, as you. Only deploy steps to
  "This computer" are given the socket, for that step only. Use the compose setup for stronger isolation.
- `docker-compose.host-socket.yml` restores the old host-socket mode for machines that cannot run the engine; it
  makes the worker equivalent to root on the host.
- Sandboxes have network egress by default (agents install packages and call model APIs). Put them on a restricted
  network (`SPECLOOM_SANDBOX_NETWORK`) with an egress proxy to allow-list destinations.
- `SPECLOOM_AUTH=none` (which also needs `SPECLOOM_ALLOW_NO_AUTH=1`) and `SPECLOOM_SANDBOX=local` exist for development only; the portal shows red warnings when
  either is active.
- Only deploy steps (playbooks T17, OP-rollback, OP-destroy) receive cloud credentials; every other task, including
  those that read untrusted source code, gets the model key alone.
- SpecLoom's own workflows still reference some GitHub Actions by tag. Pinning them to commit SHAs (Dependabot
  updates SHAs) is the next hardening step; Trivy is already run from a pinned image because its action's tags
  were hijacked in March 2026.
- AI agents can still produce insecure code. Gates reduce, not remove, this risk; keep human review at release.
