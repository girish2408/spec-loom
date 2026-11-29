# Infrastructure request — <product> / <environment>

For the infra team. Provision exactly these resources, then approve "Infra team provisioned the requested
resources" in SpecLoom. The deploy task only deploys the application onto them.

Requested by: <requester> · Cost estimate: <per month> · Plan: docs/spec/infra-plan.md

| # | Name | Service | SKU / size | Region | Tags | Network | Notes |
|---|------|---------|------------|--------|------|---------|-------|

## Identities and access
<Managed identity / service principal for deployment, with the least roles needed.>

## Secrets to create in the vault
| Name | Purpose | Who sets the value |
|------|---------|--------------------|

## Hand back to SpecLoom
Set these as deployment variables (DEPLOY_ prefix) or write them into deploy/<env>/provisioned.json:
<resource ids, connection endpoints — never secret values>.
