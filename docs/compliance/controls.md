# Controls mapping (SOC 2, ISO/IEC 27001:2022, ISO/IEC 42001:2023)

This maps SpecLoom features to the controls auditors ask about, with where the evidence lives.

> **Important.** It is not a certification. SpecLoom helps your control environment, and your auditor assesses
> your whole environment. Control references are to the clause or Annex A topic, not the standards' full text.

| # | Control area | SOC 2 (TSC 2017) | ISO 27001:2022 Annex A | ISO 42001 Annex A | What SpecLoom does | Evidence |
|---|---|---|---|---|---|---|
| 1 | Access control & least privilege | CC6.1, CC6.3 | 5.15, 5.18, 8.2 | — | Roles (viewer, requester, architect, release-manager, admin), tenant isolation, per-task credential scoping (model only / deploy / admin with Decision) | `/audit`, `/auth/tokens`, ledger Decisions |
| 2 | Identity lifecycle | CC6.2 | 5.16, 5.17 | — | OIDC SSO; SCIM provisioning; deprovisioning blocks sign-in and revokes tokens; single-use setup token | SCIM logs, `/audit` (`token.*`) |
| 3 | Segregation of duties | CC5.1, CC6.1 | 5.3 | — | Run starter cannot approve its CR, merge or release; delegation is time-boxed and audited | approvals with `decided_by`, ledger |
| 4 | Change management | CC8.1 | 8.32 | A.6.2.x | Requirements baseline, every change a numbered CR with delta spec, approvals, tests, PR | product ledger, `docs/spec/changes/` |
| 5 | Secure development | CC8.1 | 8.25, 8.26, 8.27, 8.28 | A.6.2.4 | Threat model per product, contracts frozen before code, three reviewers, adversarial ADR review | `docs/spec/`, review verdicts |
| 6 | Security testing | CC7.1 | 8.8, 8.29 | — | SAST, SCA, secrets, IaC, SBOM + licence policy, DAST, test integrity | `docs/security/code-analysis.md`, SARIF |
| 7 | Vulnerability management | CC7.1 | 8.8 | — | Weekly scans and Dependabot in each product's CI; framework health checks tool pins and known-bad versions | product `security.yml`, framework-health issue |
| 8 | Supply chain | CC9.2 | 5.19–5.23, 8.30 | A.10.x | Signed images (Sigstore), provenance attestations, SBOMs, pinned and checksum-verified tools, licence/IP check | release assets, `docs/security/sbom.cdx.json` |
| 9 | Logging & monitoring | CC7.2, CC7.3 | 8.15, 8.16 | A.6.2.8 | Hash-chained audit log, SIEM export (Splunk HEC / JSON / CEF), OpenTelemetry traces | `/audit/export`, SIEM |
| 10 | Log retention & integrity | CC7.2 | 8.15 | — | Retention only after SIEM delivery; checkpoints keep the chain verifiable | `audit_checkpoints`, `/audit/verify` |
| 11 | Secrets & cryptography | CC6.1, CC6.7 | 8.24 | — | Keys sealed to the worker (X25519 + AES-GCM) or Vault / Key Vault / Secrets Manager; never in prompts or images | Settings → Keys, secrets backend config |
| 12 | Data protection & privacy | C1.1, P-series | 5.34, 8.11, 8.12 | A.7.x | PII/secret redaction in prompt logs; model-provider policy per tenant; local-model mode | `prompt_logs`, Org Profile `models` |
| 13 | AI system governance | — | — | A.2, A.3, A.5, A.6 | Human approvals by autonomy level, adversarial review, lessons and framework proposals, reproducibility (prompt hashes, playbook versions, model ids) | ledger, `/runs/{id}/evidence`, retro files |
| 14 | AI system impact & use | — | — | A.5.x, A.9.x | Model-provider allow-list, sandbox guard, prompt-injection defences ("data, not instructions"), no secrets to agents | Org Profile, guardrail pack |
| 15 | Third-party/external dependencies | CC9.2 | 5.19, 5.20 | A.10.x | External dependency nodes: fixed asks, proof checks, manual = unproven, exchange log, ServiceNow records | `docs/external/` |
| 16 | Availability & recovery | A1.2, A1.3 | 5.29, 5.30, 8.13, 8.14 | — | Helm chart with HPA workers, PDBs, HA Postgres option, nightly verified backups, run leases and adoption | Helm values, backup CronJob logs |
| 17 | Capacity & cost | A1.1 | 8.6 | — | Budget governor, budget-aware model routing, chargeback | `/chargeback`, run cost |
| 18 | Incident response | CC7.4, CC7.5 | 5.24–5.28 | — | Rollback and destroy ops runs; retro protocol with escalation | ops runs in ledger, retro files |
| 19 | Policy & standards currency | CC1.x, CC2.x | 5.1, 5.36 | A.2.x | Packs reviewed on a schedule against `packs/standards.yaml`; framework changelog | Framework health page, `docs/framework-changelog.md` |

## Your part
- Run SpecLoom inside your own controls (network, endpoint, HR).
- Keep the SIEM and backups in your retention policy.
- Review access quarterly from `/auth/tokens` and SCIM.
- Keep evidence of the third-party penetration test of your deployment.
