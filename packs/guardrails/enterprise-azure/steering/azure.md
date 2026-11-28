# Azure steering (Enterprise Azure example)

- Deploy only to `uaenorth` or `uaecentral`. Data must not leave the UAE.
- Use only the allowed services listed in `pack.yaml`. Anything else needs an architecture exception.
- All secrets come from Azure Key Vault via managed identity. No connection strings in app settings.
- Authenticate users with Microsoft Entra ID (OIDC). No local user tables for staff.
- Every resource carries the tags: owner, cost-center, env, data-classification.
- Provisioning mode is `request-file`: generate `infra/requests/<env>.md` describing every resource, its SKU and
  cost estimate, for the infra team to approve and provision. Do not run `tofu apply` yourself.
