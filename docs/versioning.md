# Versioning and support policy

SpecLoom uses [Semantic Versioning 2.0](https://semver.org): `MAJOR.MINOR.PATCH`.

| What | Breaking change means… | Bump |
|---|---|---|
| REST API (`/api/*`, OpenAPI at `/openapi.json`) | removing or renaming an endpoint or field, a field becoming required, a stricter type | MAJOR |
| CLI (`specloom …`, `npx spec-loom …`) | removing a command or flag, changing its meaning | MAJOR |
| Packs (stacks, guardrails, playbooks, templates) | a pack id removed, a gate made stricter by default, a playbook output path renamed | MAJOR |
| Database | any migration that cannot run forwards automatically | MAJOR |
| New endpoint, field, gate (off by default), playbook, stack, harness | — | MINOR |
| Bug fix, security fix, dependency update, wording | — | PATCH |

Rules
- Before 1.0, MINOR may contain breaking changes; they are listed under **Changed** / **Removed** in the changelog.
- Deprecations are announced one MINOR ahead with a warning in the API response header `Deprecation` and in the
  changelog, and removed no earlier than the next MAJOR.
- The latest MINOR gets fixes; security fixes are back-ported to the previous MINOR for 6 months.
- Every product SpecLoom builds records the framework version in `docs/governance/framework.json` (see
  docs/specs/trust.md); the upgrade notes in the changelog say what products in flight need.
- Pack versions (`version:` in each pack) follow the same rules on their own and are listed in
  docs/framework-changelog.md.

Release steps: docs/releasing.md.
