# Security Policy

## Reporting a vulnerability
Please do not open a public issue. Use GitHub's private vulnerability reporting on this repository. You will get an
acknowledgement within 3 business days.

## Security model (v0.3) — see docs/specs/enterprise.md

| Area | Control |
|---|---|
| Trust boundaries | The **API** (control plane) holds no model or cloud credentials, has no Docker socket and never runs generated code. The **worker** (execution plane) runs tasks. |
| Task isolation | `SPECLOOM_SANDBOX=docker`: every agent task and every gate command runs in its own container — non-root, `--cap-drop ALL`, `no-new-privileges`, read-only root, tmpfs scratch, CPU/memory/PID limits, wall-clock timeout. |
| Credential scoping | Builders get only their model key; only deploy and cloud-verification tasks get the deploy identity (`DEPLOY_*` preferred); test, lint, k6, Checkov and Schemathesis commands get no secrets. Secret values are passed via the Docker client's environment, never on a command line. |
| Isolation of work | Each task works in its own Git worktree; only its owned paths are merged; anything else is dropped. |
| Identity | `SPECLOOM_AUTH=token` (hashed personal access tokens with roles) or `proxy` (company SSO through oauth2-proxy; forwarded identity headers are trusted only from `SPECLOOM_TRUSTED_PROXY`). Every approval checks the approver role. |
| Audit | Every state-changing action is appended to a hash-chained audit log; `GET /audit/verify` detects any edit. |
| Secrets in code | Product repos ignore `*.tfstate*`, `.terraform/`, `*.tfvars`, `.env*`; the security gate fails if any is tracked, plus policy rules and gitleaks. |
| Model data residency | Claude via Amazon Bedrock or Google Vertex AI; Azure OpenAI and other OpenAI-compatible endpoints via the generic harness. |
| Network | All published ports bind to `127.0.0.1`; the database is not published. CORS is limited to the portal origin. |

## Residual risks you should know
- The **worker** mounts the Docker socket to start sandboxes, so it is a privileged component: run it on a dedicated
  host or VM, not on a shared workstation, for production use. Rootless Docker or a remote Docker host reduces this.
- Sandboxes have network egress by default (agents install packages and call model APIs). Put them on a restricted
  network (`SPECLOOM_SANDBOX_NETWORK`) with an egress proxy to allow-list destinations.
- `SPECLOOM_AUTH=none` and `SPECLOOM_SANDBOX=local` exist for development only; the portal shows red warnings when
  either is active.
- AI agents can still produce insecure code. Gates reduce, not remove, this risk; keep human review at release.
