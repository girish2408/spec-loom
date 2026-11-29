# Releasing SpecLoom

A release publishes the same version in four places: `pip install spec-loom`, `npx spec-loom`, and the Docker images
`ghcr.io/<owner>/spec-loom` (portal + API + worker) and `ghcr.io/<owner>/spec-loom-sandbox` (what agents run in).

## One-time setup (owner of the GitHub repository)
1. **PyPI**: create an account at pypi.org → *Your projects → Publishing → Add a pending publisher*: project
   `spec-loom`, owner `girish2408`, repository `spec-loom`, workflow `release.yml`, environment `pypi`.
   In GitHub: *Settings → Environments → New environment* `pypi`.
2. **npm**: create an account at npmjs.com → *Access Tokens → Generate (Automation)*. In GitHub: *Settings → Secrets
   and variables → Actions → New secret* `NPM_TOKEN`.
3. **GHCR**: after the first release, open *Packages* on your GitHub profile → `spec-loom` and `spec-loom-sandbox` →
   *Package settings → Change visibility → Public* (so `npx spec-loom up` can pull without signing in).
4. Choose a licence before the first public release (there is no LICENSE file yet).

## Every release
1. Set the same version in `apps/api/pyproject.toml`, `apps/api/specloom/__init__.py` and
   `packages/spec-loom/package.json`.
2. Merge to `main`, then tag: `git tag v0.6.0 && git push origin v0.6.0`.
3. The **Release** workflow checks the versions match, builds multi-arch images, publishes PyPI (trusted
   publishing), npm (with provenance) and a GitHub release with the wheel attached.
   *Actions → Release → Run workflow* with *dry run* builds everything without publishing.

## Before the packages are published
- pip: `pip install "spec-loom @ https://github.com/girish2408/spec-loom/releases/download/v0.6.0/spec_loom-0.6.0-py3-none-any.whl"`
  (after a GitHub release), or build it yourself: `scripts/build_python_package.sh && pip install apps/api/dist/*.whl`.
- Docker without the npm package: from a checkout, `docker compose up --build` builds the same stack locally
  (the worker builds the sandbox image inside SpecLoom's own engine on first start).
