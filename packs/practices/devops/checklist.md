# DevOps review checklist

- [ ] Trunk-based flow, protected main, conventional commits, automated SemVer + changelog.
- [ ] Actions pinned to SHAs; base images pinned; Dependabot/Renovate on.
- [ ] Images signed (cosign) with provenance; SBOM attached to the release.
- [ ] Pipelines use OIDC federation; no static cloud keys anywhere.
- [ ] Canary/blue-green with automatic rollback; feature flags via OpenFeature; GitOps where chosen.
- [ ] IaC policy gate green; admission policies on clusters.
- [ ] Containers non-root, minimal, read-only, with probes and limits; hadolint clean.
