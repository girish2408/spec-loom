# Security Policy

## Reporting a vulnerability
Please do not open a public issue. Email the maintainer or use GitHub's private vulnerability reporting on this
repository. You will get an acknowledgement within 3 business days.

## Security model (v0.1)
| Area | Control |
|---|---|
| Secrets | API keys are read from `.env` / environment only. Never stored in the database, never shown in the portal, never written into generated products (Constitution Article X). |
| Network | API, portal and database bind to `127.0.0.1` only. The database is not published to the host. CORS is limited to the portal origin. |
| Isolation | Products are written only under the workspace root, which must be outside the framework tree; file reads through the API are confined to the product folder. Sources for adoption are mounted read-only. |
| Agents | Each task is told the exact paths it owns. The generic harness enforces this; CLI harnesses run with edit-accept mode inside the product folder. Per-task container sandboxes are on the roadmap (M6). |
| Gates | Built-in policy rules (private keys, cloud keys, hard-coded passwords) plus gitleaks when installed. Gates fail closed. |
| Containers | API and portal run as non-root users. |

## Deployment credentials
Cloud credentials (Azure service principal, AWS keys, GCP service account, Railway token, Expo token) come only from
`.env`. Use least-privilege identities scoped to one resource group / project. Agents receive them as environment
variables inside the API container and are instructed never to print them. The local target mounts the Docker
socket, which gives the API control of your Docker engine; remove that mount if you only deploy to clouds.

## Known limitations
- v0.1 is single-user and has no authentication. Run it only on a trusted machine; do not expose ports publicly.
- CLI harnesses can run shell commands inside the product folder. Review generated code before deploying it.
