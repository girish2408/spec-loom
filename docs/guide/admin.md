# Admin guide

## Sign-in and roles
| `SPECLOOM_AUTH` | Use it for | Notes |
|---|---|---|
| `token` (default) | Small teams, pilots | The setup token (`SPECLOOM_BOOTSTRAP_ADMIN_TOKEN`) works **once**: the first sign-in swaps it for a personal admin token. Remove it from the environment afterwards. |
| `proxy` | Company single sign-on | Put oauth2-proxy (or your gateway) in front; set `SPECLOOM_TRUSTED_PROXY` to its network. Roles come from the Org Profile `access:` map of groups/emails. |
| `none` | Local development only | Refused unless `SPECLOOM_ALLOW_NO_AUTH=1`; everyone is admin. |

Built-in roles: `viewer`, `requester`, `architect`, `admin`, `platform-admin` (multi-tenant). Every approval,
token, key and decision is written to the audit log (**Audit** page, `GET /audit`).

## Keys and secrets
Model and cloud keys go in **Settings → Keys**. They are sealed with the worker's `SPECLOOM_SECRET_KEY`
(X25519 + AES-GCM): the API stores them but cannot read them. Each task receives only the keys its playbook needs.

## Network and HTTP protection
- Security headers on every response (CSP, frame denial, nosniff; HSTS when served over HTTPS).
- Rate limits per client and token: `SPECLOOM_RATE_LIMIT_PER_MIN` (default 600) and
  `SPECLOOM_AUTH_RATE_LIMIT_PER_MIN` for sign-in endpoints (default 20). The limiter is per process: with several
  API replicas, also limit at your gateway.
- Bind ports to `127.0.0.1` (the default compose file does) and expose SpecLoom only through your reverse proxy.

## Sandboxes
`SPECLOOM_SANDBOX=docker` (default) runs every task in its own container on the isolated sandbox engine, with
`SPECLOOM_SANDBOX_MEMORY`, `SPECLOOM_SANDBOX_CPUS` and `SPECLOOM_SANDBOX_NETWORK` limits. Deploy steps get a
separate, deploy-only Docker access; agents never see the host socket.

## Several companies on one install
`SPECLOOM_TENANCY=multi`: each organisation gets its own workspace, keys, lessons, ledger, audit and budget.
Platform admins create organisations under **Organisations**.

## Scaling, backup and upgrades
- Run more workers (`docker compose up --scale worker=3`); runs are leased, so a crashed worker's runs are adopted.
- Back up Postgres (`pg_dump`) and the workspace volume together; the ledger's hash chain detects edits.
- Upgrades: read the changelog's **Upgrade notes**, back up, pull the new images, restart. Schema changes are
  applied at start-up.

## Keeping SpecLoom current
The **Framework health** page lists overdue pack reviews and proposals learnt from runs. A weekly workflow checks
analysis-tool releases. See [evolution](../specs/evolution.md).
