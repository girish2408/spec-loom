# Editions

SpecLoom is **open core**. The Community edition is Apache-2.0 and complete for a team building its own products.
The Enterprise edition adds what large organisations need to run it across many teams under audit. This file is
the contract for what goes where. Today every feature ships in one build so pilots can use all of it; licence
enforcement (a signed licence file) arrives with the first commercial release, and features marked Enterprise below
will then need it.

| Area | Community (Apache-2.0) | Enterprise |
|---|---|---|
| Engine | Task graph, parallel lanes, gates and fix loops, scheduler (locks, critical path, review windows), all playbooks | — |
| Harnesses | Claude Code, Codex, generic, simulated | Model-provider policy per tenant, local-model routing |
| Governance | Requirements baseline, CRs, ledger, lessons, framework evolution | Segregation of duties, approval delegation, SIEM audit export with retention |
| Security | Full code-analysis toolchain, sandboxing, sealed keys, prompt-injection defences | Prompt logging with PII redaction, licence/IP checks on generated code |
| Identity | Tokens, single sign-on through a proxy | Native OIDC/SAML, SCIM provisioning, fine-grained roles |
| Integrations | Webhooks, REST API, plugin interface, Teams/Slack notifications | Jira, Azure DevOps Boards, ServiceNow, SonarQube connectors; Teams/Slack approvals |
| Scale | One tenant, Docker Compose | Multi-tenancy, Helm chart with autoscaling and HA Postgres, chargeback |
| Delivery leaders | Run board, cost per run | Portfolio dashboard (DORA, cost), programme view, estimation, client sign-off pack |
| Support | Community (GitHub issues) | SLA, security advisories ahead of disclosure, upgrade assistance |

Principles
1. Security fixes and the security gates are never Enterprise-only.
2. Nothing moves from Community to Enterprise once released.
3. Enterprise code may depend on Community code, never the reverse.

Pricing and the commercial licence are set by the project owner and published separately.
