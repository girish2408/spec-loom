---
id: T11
title: Infrastructure as code + CI
role: devops-engineer
reads: [docs/spec/infra-plan.md, docs/spec/architecture.md, docs/spec/guardrails.yaml, docs/spec/nfr.md]
templates:
  infra/requests/README.md: infra-request.md
  .github/workflows/security.yml: ci-security.yml
  .github/dependabot.yml: dependabot.yml
done_when:
  - The infra code creates exactly the resources in infra-plan.md, nothing more.
  - Every resource has the required tags and sits in an allowed region; only allowed services are used.
  - Secrets come from the cloud vault or CI secrets, never from files in the repository.
  - One codebase for every environment, parameterised by environment name; remote state is configured.
  - CI runs lint, unit tests and the build for every lane on each pull request.
  - .github/workflows/security.yml runs the same code analysis as SpecLoom's gate (SAST, SCA, secrets, IaC, SBOM) on every pull request and weekly, and .github/dependabot.yml keeps dependencies, base images and actions updated.
  - Nothing is applied in this task.
exit_verification:
  - "test -s .github/workflows/ci.yml"
  - "test -s .github/workflows/security.yml"
---

## Purpose
The policy gate checks this code against the company guidelines (regex rules and Checkov) before anything is
deployed. The deploy task (T17) runs it later. Write it so that a cloud engineer at the company would approve it.

## Read first
- infra-plan.md (the list of resources), guardrails.yaml, architecture.md (deployment section).

## Steps
1. Follow the context above for the target (local Docker Compose, or OpenTofu for a cloud).
2. Modules per concern (network, data, compute, identity, observability). Variables for environment and region.
3. Tags: a `locals` block with the required tags merged into every resource.
4. Secrets: create vault references only; never put a value in code or in tfvars committed to git.
5. Dockerfile per service: pinned base image, non-root user, health check, no secrets in layers.
6. docker-compose.yml for local development that mirrors production services.
7. `.github/workflows/ci.yml`: install, lint, test, build for each lane; cache dependencies.
   `.github/workflows/security.yml` from the template: the product keeps being scanned after SpecLoom hands it
   over. `.github/dependabot.yml` for every package ecosystem the product uses, Docker and GitHub Actions.
8. If the provisioning mode is request-file, also write `infra/requests/` (see the template): the infra team
   provisions from that request, and you only deploy onto what they create.

## Common mistakes
- `0.0.0.0/0` inbound rules, public IPs on VMs, storage with public access — the policy gate rejects them.
- A different code path per environment.
- Running `apply` here. This task only writes code.
