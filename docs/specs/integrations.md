# Integrations

## Outbox
Events are written to an outbox and delivered by the worker with retries (at least once, up to 8 attempts):
- `run.passed` / `run.failed`
- `approval.needed` / `approval.decided`
- `cr.raised` / `cr.status`
- `deviation`
- `external.opened`
- `release`

## Webhooks
- **Create.** `POST /webhooks` (admin) with an https URL and event filter. The signing secret is shown once and
  stored sealed for the worker.
- **Payload.** JSON `{id, kind, tenant, created_at, data}`.
- **Headers.** `X-SpecLoom-Event`, and `X-SpecLoom-Signature: sha256=<HMAC-SHA256(secret, body)>`.

## Work tracking and ITSM
Enable each system in the Org Profile under `integrations:` (`jira: {project: SPEC}`, `azure-boards: {project:
Core}`, `servicenow: {assignment_group: Network}`, `slack: {channel: C0123}`, `teams: {webhook_url: …}`).

| System | What syncs | Keys |
|---|---|---|
| Jira Cloud / DC | CR → issue; CR status → workflow transition | JIRA_URL, JIRA_EMAIL, JIRA_API_TOKEN |
| Azure DevOps Boards | CR → work item; CR status → state | AZURE_DEVOPS_ORG_URL, AZURE_DEVOPS_PAT |
| ServiceNow | External dependency → change/request record with the fixed asks | SERVICENOW_URL, SERVICENOW_USER, SERVICENOW_PASSWORD |

`GET /integrations/links` shows where each item lives.

## External dependencies
`external_dependencies` on the intake become wait nodes in parallel with the build; the release point waits for
them. The rules are the same as the waits section of governance.md:
- fixed asks
- a contract file
- a checker for each ask
- manual confirmations counted as unproven
- an exchange log

## Code quality tools
SonarQube is native (`security.toolchain.sast.sonarqube`):
- **Scanner mode** runs sonar-scanner and waits for the quality gate.
- **`gate_only`** reads the gate your CI produced.

Snyk, Checkmarx, Veracode and Fortify are `custom` entries with their own keys and SARIF output (examples in the
default pack).

## Identity
| Mode | How |
|---|---|
| `token` | Personal access tokens; single-use setup token |
| `oidc` | Native OpenID Connect (Entra ID, Okta, Auth0, Keycloak). The portal uses Authorization Code + PKCE; the API verifies ID tokens against the issuer's JWKS (signature, issuer, audience, expiry). Roles come from the groups claim through Org Profile `access:`. |
| `proxy` | Any SSO proxy (oauth2-proxy, or a SAML-capable proxy for SAML-only providers) passing identity headers from a trusted network |

**SCIM 2.0** (`/scim/v2/Users`, `/scim/v2/Groups`, bearer `SPECLOOM_SCIM_TOKEN`):
- The identity provider provisions users and groups.
- Deactivating a user blocks sign-in and revokes their tokens.
- Groups feed role mapping.

## Approvals
- **Role check.** Same rules everywhere (`approvals.py`): the approver role, or an active **delegation**
  (`POST /delegations`, at most 90 days).
- **Segregation of duties.** Whoever started a run cannot approve its CR, merge or release. Set this with Org
  Profile `segregation_of_duties: [change_request, feature_merge, release]`.
- **Slack.** An Approve button is checked against Slack's signature (HMAC, 5-minute window). The clicker's email
  must hold the role.
- **Teams.** Adaptive Cards with a link to the approval.

## Plugins
Python entry points: `specloom.gates`, `specloom.harnesses`, `specloom.integrations`. Plugins cannot replace
built-in gates. Load errors are shown on `/meta`.
