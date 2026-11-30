# API reference

SpecLoom API 0.6.0. Every path is also served under `/api` (the portal and SSO proxy use that). Authenticate with `Authorization: Bearer <token>`, or through the SSO proxy. Machine-readable schema: [openapi.json](openapi.json); interactive docs at `/docs` on a running server.

## approvals

| Method | Path | What it does |
|---|---|---|
| `POST` | `/approvals/{approval_id}` | Decide |

## audit

| Method | Path | What it does |
|---|---|---|
| `GET` | `/audit` | Audit Log |
| `GET` | `/audit/verify` | Audit Verify |

## auth

| Method | Path | What it does |
|---|---|---|
| `POST` | `/auth/bootstrap` | Exchange the single-use setup token for a personal admin token (the setup token then stops working). |
| `GET` | `/auth/me` | Me |
| `GET` | `/auth/tokens` | List Tokens |
| `POST` | `/auth/tokens` | Create Token |
| `POST` | `/auth/tokens/{token_id}/revoke` | Revoke Token |

## evolution

| Method | Path | What it does |
|---|---|---|
| `GET` | `/evolution` | Framework Health |
| `GET` | `/evolution/changes.md` | Framework Changes |
| `POST` | `/evolution/proposals/{proposal_id}` | Decide Proposal |
| `POST` | `/evolution/scan` | Framework Scan |

## governance

| Method | Path | What it does |
|---|---|---|
| `GET` | `/governance/ledger` | Governance Ledger |
| `GET` | `/governance/products` | Governance Products |

## health

| Method | Path | What it does |
|---|---|---|
| `GET` | `/health` | Health |

## intake

| Method | Path | What it does |
|---|---|---|
| `POST` | `/intake/review` | Intake Review |

## lessons

| Method | Path | What it does |
|---|---|---|
| `GET` | `/lessons` | Lessons |
| `POST` | `/lessons` | Add Lesson |
| `GET` | `/lessons/export` | Lessons Export |
| `PATCH` | `/lessons/{lesson_id}` | Edit Lesson |

## meta

| Method | Path | What it does |
|---|---|---|
| `GET` | `/meta` | Meta |

## metrics

| Method | Path | What it does |
|---|---|---|
| `GET` | `/metrics` | Metrics |

## packs

| Method | Path | What it does |
|---|---|---|
| `GET` | `/packs` | List Packs |
| `GET` | `/packs/guardrails/{pack_id}` | Guardrail Detail |

## playbooks

| Method | Path | What it does |
|---|---|---|
| `GET` | `/playbooks` | The markdown that drives every task: playbooks, templates, roles and review guides (with org overlay). |

## projects

| Method | Path | What it does |
|---|---|---|
| `GET` | `/projects` | Projects |
| `POST` | `/projects` | Create Project |

## runs

| Method | Path | What it does |
|---|---|---|
| `GET` | `/runs/{run_id}` | Run Detail |
| `POST` | `/runs/{run_id}/actions` | Run Action |
| `POST` | `/runs/{run_id}/change-requests` | Raise Change Request |
| `GET` | `/runs/{run_id}/deployment` | Run Deployment |
| `GET` | `/runs/{run_id}/dot` | Run Dot |
| `GET` | `/runs/{run_id}/events` | Events Stream |
| `GET` | `/runs/{run_id}/events/list` | Events List |
| `GET` | `/runs/{run_id}/file` | Run File |
| `GET` | `/runs/{run_id}/files` | Run Files |
| `POST` | `/runs/{run_id}/ops` | Run Ops |

## settings

| Method | Path | What it does |
|---|---|---|
| `GET` | `/settings/keys` | List Keys |
| `PUT` | `/settings/keys/{name}` | Put Key |
| `DELETE` | `/settings/keys/{name}` | Delete Key |

## tenants

| Method | Path | What it does |
|---|---|---|
| `GET` | `/tenants` | Tenants |
| `POST` | `/tenants` | Create Tenant |

## workspace

| Method | Path | What it does |
|---|---|---|
| `GET` | `/workspace` | Workspace Listing |
