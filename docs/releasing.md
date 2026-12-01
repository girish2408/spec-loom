# Releasing SpecLoom

Pushing a tag `vX.Y.Z` always publishes a **GitHub release** with the wheel (signed provenance, SBOM) and the Docker
images `ghcr.io/<owner>/spec-loom` and `ghcr.io/<owner>/spec-loom-sandbox`. **PyPI** and **npm** publish only once they
are switched on (below); until then those steps are skipped with a notice, so the release still goes out.

## One-time setup (owner of the GitHub repository)
1. **PyPI**: create an account at pypi.org → *Your projects → Publishing → Add a pending publisher*: project
   `spec-loom`, owner `girish2408`, repository `spec-loom`, workflow `release.yml`, environment `pypi`.
   In GitHub: *Settings → Environments → New environment* `pypi`, then *Settings → Secrets and variables → Actions →
   Variables → New variable* `PUBLISH_PYPI` = `true`.
2. **npm**: create an account at npmjs.com → *Access Tokens → Generate (Automation)*. In GitHub: *Settings → Secrets
   and variables → Actions → New secret* `NPM_TOKEN`, and the variable `PUBLISH_NPM` = `true`.
3. **GHCR**: after the first release, open *Packages* on your GitHub profile → `spec-loom` and `spec-loom-sandbox` →
   *Package settings → Change visibility → Public* (so `npx spec-loom up` can pull without signing in).

## Every release
1. Set the same version in `apps/api/pyproject.toml`, `apps/api/specloom/__init__.py` and
   `packages/spec-loom/package.json`.
2. Move the `[Unreleased]` entries in CHANGELOG.md under `## [X.Y.Z] - date`, merge to `main`, then tag:
   `git tag vX.Y.Z && git push origin vX.Y.Z`.
3. The **Release** workflow checks the versions match, builds multi-arch images, publishes PyPI (trusted
   publishing), npm (with provenance) and a GitHub release with the wheel attached.
   *Actions → Release → Run workflow* with *dry run* builds everything without publishing.

## Before the packages are published
- pip: `pip install "https://github.com/girish2408/spec-loom/releases/download/v0.7.0/spec_loom-0.7.0-py3-none-any.whl"`
  (after a GitHub release), or build it yourself: `scripts/build_python_package.sh && pip install apps/api/dist/*.whl`.
- Docker without the npm package: from a checkout, `docker compose up --build` builds the same stack locally
  (the worker builds the sandbox image inside SpecLoom's own engine on first start).
