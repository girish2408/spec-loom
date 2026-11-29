# Instructions for AI agents working on the SpecLoom repository

- Read `docs/specs/constitution.md` first; its articles apply to SpecLoom's own code.
- Spec first: update `docs/specs/` before changing behaviour.
- API: `apps/api` (FastAPI, SQLAlchemy 2, asyncio runner). Run `ruff check specloom tests && mypy specloom && pytest -q -m "not slow"` while working and the full `pytest -q` before finishing.
- Portal: `apps/web` (Next.js App Router, TypeScript strict). Run `npm run typecheck && npm run build`.
- Never write generated products inside this repository. Never commit `.env` or keys.
- Keep the portal understandable for non-technical users: every screen says what to do next.
