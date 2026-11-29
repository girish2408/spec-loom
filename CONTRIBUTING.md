# Contributing to SpecLoom

SpecLoom is built the way it builds products: **spec first**.

1. Change the relevant file in `docs/specs/` first (constitution, product spec or architecture).
2. Implement the change in `apps/api` or `apps/web`.
3. Add or update tests. Every runner/graph behaviour needs a test in `apps/api/tests/`.
4. Run the checks below. CI runs the same.

```bash
# API
cd apps/api && pip install -e ".[dev]" && ruff check specloom tests && mypy specloom
pytest -q -m "not slow"   # ~10 s: everything except whole runs
pytest -q                 # everything, ~8 min (CI also enforces 80% coverage)
# Portal
cd apps/web && npm ci && npm run typecheck && npm run build
# Everything together
docker compose up --build
```

## Conventions
- Conventional commits (`feat:`, `fix:`, `docs:`, `refactor:`, `test:`, `chore:`).
- Python: type hints everywhere, ruff clean, no blocking calls on the event loop (use `asyncio.to_thread`).
- Portal: TypeScript strict, no secrets in the browser, every page explains to a first-time user what to do next.
- Packs are data, not code: new stacks, guardrails and org profiles are YAML files in `packs/`.

## Adding a harness
Implement the `HarnessAdapter` protocol in `apps/api/specloom/harness/`, register it in `harness/__init__.py`,
render instructions with `render_prompt()`, respect `task.owns`, and report `cost_usd`.
