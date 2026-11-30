# Threat model: SpecLoom itself (STRIDE)

**Scope.** The portal and API, workers, the sandbox engine, the database, the workspace (product repositories),
connectors, and AI providers.

**Assets.**
- customer source code
- model and cloud credentials
- approvals and the ledger
- the audit trail
- generated products

## Trust boundaries
1. **Browser → API.** Authenticated with OIDC, a token, or the proxy.
2. **API → worker.** Through the database: commands, leases, the outbox.
3. **Worker → sandbox engine.** Docker over TLS; one container per task.
4. **Sandbox → model provider and the internet.** Network policy, the provider allow-list.
5. **Worker → external tools.** Git hosts, Jira, ServiceNow, SIEM, webhooks.

## Threats and mitigations
| STRIDE | Threat | Mitigation | Residual |
|---|---|---|---|
| Spoofing | Stolen setup token used later | Single-use, exchanged at first sign-in; rate-limited sign-in | Until first use, the token is a secret: deliver it out of band |
| Spoofing | Forged identity headers | Proxy mode only accepts headers from `SPECLOOM_TRUSTED_PROXY` networks | Misconfigured networks |
| Spoofing | Forged Slack approval | Slack request signature with a 5-minute window; approver email must hold the role | A compromised Slack account of an approver |
| Tampering | Edit history of decisions | Ledger and audit are hash-chained; ledger-lint gate; SIEM copy outside SpecLoom | A DB admin can rewrite both chains: rely on the SIEM copy |
| Tampering | Agent weakens tests to pass | Test-integrity gate (deleted/skipped tests, coverage drop), reviewers, core rules | Subtle assertion weakening: reviewers must catch it |
| Tampering | Malicious content in a repo steers the agent (prompt injection) | Source scan for hidden Unicode and instruction-like text; "data, not instructions" prompt block; sandbox guard; no credentials in non-deploy tasks | New injection styles: keep reviewers and gates |
| Tampering | Compromised tool or action in the supply chain | Pinned versions, SHA-256 verification, known-bad list, Trivy from a pinned image; signed releases | Actions pinned by tag in SpecLoom's own CI (next: SHA pins) |
| Repudiation | "I did not approve that" | Every decision audited with actor, delegation and channel; ledger Decision | — |
| Information disclosure | Model key exfiltrated by an agent | Keys sealed; task gets only its keys; `printenv`/`env` denied; secrets scanning on outputs | A model could still echo a key it received: keep model keys scoped and rotate |
| Information disclosure | Code sent to a disallowed AI provider | Provider derived from harness configuration and checked at creation and before every task | A wrong base URL inside an allowed provider |
| Information disclosure | Tenant A sees tenant B | Tenant ContextVar, per-tenant keys, workspace, lessons, ledger, audit filters; tests for isolation | Platform admins see all by design |
| Information disclosure | PII in prompt logs | Redaction before storage; retention | Unknown PII formats |
| Denial of service | Sign-in brute force / API flooding | Rate limits (per IP + token), stricter on `/auth/*` | Per-process limiter: add a gateway limit for many replicas |
| Denial of service | Runaway cost | Budget governor, budget-aware routing, per-tenant monthly budget | — |
| Elevation of privilege | Agent escapes to host | No host Docker socket; separate sandbox engine; non-root containers; gVisor/Kata/sysbox optional; deploy-only Docker access | The dind engine is privileged: isolate its node pool |
| Elevation of privilege | Agent uses admin cloud rights | Deploy identity by default; admin identity only with an approved ledger Decision for that task | Over-broad deploy service principal: scope it to the product |
| Elevation of privilege | Plugin replaces a security gate | Plugins cannot override built-in gates; load errors visible | Plugins run in-process: install only reviewed plugins |

## Review
- Re-review this model with each MINOR release, and whenever a new connector or harness is added.
- Findings from the third-party penetration test are tracked as framework proposals.
