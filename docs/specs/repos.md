# Existing repositories, multi-repo programmes and the supported matrix

## 1. Change requests on any Git repository, ending in a pull request
A change request whose target is a Git URL (GitHub, GitLab, Azure Repos; https or ssh) runs like this:
1. **Clone.** SpecLoom clones the repository into the workspace.
2. **Follow the repo.** It reads the repo's conventions (§2) and works on a branch named the repo's way.
3. **Hand over.** It finishes with a **pull request** (`deliver_as: pull_request`, the default for Git URLs)
   instead of merging and deploying. The repository's own CI and reviewers take it from there.

Gates before the PR:
- tests, using the repo's own commands
- security scan
- test integrity
- the anti-regression checklist
- cross-repo contracts, inside a programme
- CODEOWNERS reviewers (§2)

Tokens:
- `GITHUB_TOKEN` (`GITHUB_API_URL` for Enterprise)
- `GITLAB_TOKEN` (`GITLAB_API_URL` for self-managed)
- `AZURE_DEVOPS_PAT`

A token is sent as a one-command HTTP header and never stored in `.git/config`. Simulated runs, and repos without
a remote, write `docs/governance/pull-request.md` instead.

## 2. Respecting each repository
- **Conventions** (`repos.conventions`). Lanes come from the repo's own build files, each with its own lint and test
  command:
  - package.json scripts
  - Maven / Gradle
  - .sln / .csproj
  - pyproject
  - go.mod
  - Makefile

  CI (GitHub, GitLab, Azure, Jenkins) and the branch prefix (from CONTRIBUTING.md) are read too. The repo's
  commands replace the company stack's.
- **CODEOWNERS** (`g.owners`). The paths in the impact analysis are mapped to owners (last match wins). Owners
  are written next to the impact file and appear in the approvals.
- **Large codebases** (`repos.index`).
  - A code index is built when the repository has 30 or more source files: paths, languages and symbols,
    including Java and C# methods.
  - Each agent task gets a "Relevant files" list ranked by BM25 over path and symbol terms, so it reads 15 files,
    not 15,000.

## 3. Multi-repo programmes (`programmes.py`)
A programme manifest (`POST /programmes`) lists repositories and the operations each consumer calls on each
provider.
- **Sync.** `POST /programmes/{name}/sync` clones them read-only.
- **Check.** `GET /programmes/{name}/check` proves every called operation still exists in its provider's
  OpenAPI contract.
- **Impact.** `GET /programmes/{name}/impact?repo=&ops=` lists the consumer repos a change affects, in
  dependency order (providers first).
- **CR runs.** A change request with `programme:` gets a `g.cross_contracts` gate that checks the changed contract
  against every other repo.

## 4. Adopt without migrating
`adopt_mode: in_place` keeps the application where and what it is. SpecLoom writes the missing spec and the
characterization tests into the repository and hands them over as a pull request:
- the PRD, OpenAPI and schema, reverse-engineered from the code
- the characterization tests, which must pass against today's code
- a gap report ranked by risk, with the CR that would close each gap

There is no rebuild.

## 5. Modernisation
`change_type: modernize` with `modernize_to`:
- `java21`: OpenRewrite recipes, Spring Boot 3 / Jakarta
- `angular`: AngularJS → Angular via ngUpgrade, screen by screen
- `dotnet8`: .NET Framework → .NET 8 via Upgrade Assistant, ASP.NET Core, EF Core

Characterization tests come first. Behaviour must not change, and test integrity forbids weakening tests.

## 6. Supported matrix (deep, not wide)
| Area | Supported |
|---|---|
| Stacks | Next.js + FastAPI (standard), Java 21 + Spring Boot, .NET 8 + Angular, Node + NestJS |
| CI | GitHub Actions (default), Azure DevOps (`azure-pipelines.yml`), GitLab (`.gitlab-ci.yml`) — chosen by Org Profile `standards.ci` |
| Git hosts | GitHub (incl. Enterprise), GitLab (incl. self-managed), Azure Repos |
| Infrastructure as code | Terraform / OpenTofu; Helm for Kubernetes; Bicep allowed in the enterprise-azure pack |
| Deploy targets | This computer (Docker Compose), AKS, EKS — plus Azure, AWS, GCP, Railway container services |
| Azure rules | `enterprise-azure/policies/azure.yaml`: private endpoints, TLS 1.2, HTTPS only, no public blobs, no ACR admin user, AKS local accounts off, Key Vault purge protection, no open DB firewall or SSH/RDP, no privileged pods |
