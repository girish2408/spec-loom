**Flow.** Trunk-based development by default: short-lived branches (≤ 2 days), protected main, required checks,
squash merges. Conventional Commits (`feat:`, `fix:`, `feat!:`) enforced with commitlint; releases and the changelog
are generated (release-please, semantic-release, changesets or cocogitto) with SemVer.

**Supply chain (SLSA Build L2+).** Pin third-party CI actions to a full commit SHA with the version in a comment; pin
base images by digest or exact version (never `:latest`); Dependabot or Renovate keeps them current. Every release
image is signed with cosign (keyless) and carries build provenance; produce a CycloneDX SBOM per release and attach it.

**Identity.** Pipelines reach the cloud through OIDC federation (GitHub `id-token: write` + role / workload identity
/ federated credential). No access keys, client secrets or service-account JSON in CI variables.

**Progressive delivery.** Production uses blue-green or canary (Argo Rollouts, Flagger, ECS/CodeDeploy, Cloud Run
revision traffic, Container Apps revisions) with automatic rollback when health checks or SLO burn fail. Feature flags
through the OpenFeature SDK so the provider can change. Kubernetes targets can use GitOps (Argo CD or Flux) with the
cluster state in git.

**Policy as code.** IaC is checked by the infra policy gate (Checkov + the org rules); keep custom policies as
Rego/Conftest in `policy/`. Clusters enforce admission policies with Kyverno or Gatekeeper.

**Containers.** Multi-stage builds; distroless, chiseled or slim runtime; `USER` non-root; read-only root filesystem;
no package managers or shells in production images where the stack allows; health/readiness probes and CPU/memory
requests and limits on every workload; hadolint clean.

**CI templates.** Use the company CI from the Org Profile (`standards.ci`): GitHub Actions, Azure Pipelines, GitLab CI,
Jenkins or Bitbucket Pipelines — templates are in `packs/templates/`.
