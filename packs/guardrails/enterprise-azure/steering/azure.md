# Azure steering (Enterprise Azure example)

- Deploy only to `uaenorth` or `uaecentral`. Data must not leave the UAE.
- Use only the allowed services listed in `pack.yaml`. Anything else needs an architecture exception.
- All secrets come from Azure Key Vault via managed identity. No connection strings in app settings.
- Authenticate users with Microsoft Entra ID (OIDC). No local user tables for staff.
- Every resource carries the tags: owner, cost-center, env, data-classification.
- Provisioning mode is `request-file`: generate `infra/requests/<env>.md` describing every resource, its SKU and
  cost estimate, for the infra team to approve and provision. Do not run `tofu apply` yourself.
- Infrastructure as code: Terraform (azurerm) or Bicep. Use Azure Verified Modules where one exists.
- Networking: private endpoints for every PaaS service; no public network access; NSGs deny inbound by default.
- Identity: managed identities (workload identity on AKS) for every service-to-service call; no shared keys.
- AKS: Entra ID integration with local accounts disabled, Azure Policy add-on, Defender for Containers, ACR attached
  through the kubelet identity (no admin user), images pinned by digest.
- Diagnostics: every resource sends logs and metrics to the Log Analytics workspace; retention per data class.
- TLS 1.2 minimum everywhere; HTTPS only; Key Vault with purge protection and RBAC.
