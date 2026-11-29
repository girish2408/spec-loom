# SpecLoom

Spec-driven, autonomous, governed SDLC. Type an idea (or point at an existing app), and SpecLoom runs a parallel
graph of 19+ tasks — requirements, architecture, threat model, contracts, build per lane, review, tests, deploy —
with loops, gates and human approvals, on Claude Code, Codex or any OpenAI-compatible model, to your own machine or
any cloud. Every change is a change request in a hash-chained ledger, and every mistake becomes a lesson the next
project applies.

## Install and run

```bash
pip install spec-loom          # Python 3.11+, git; Docker recommended for isolated sandboxes
specloom start                 # first run sets up ~/.specloom and opens http://localhost:8000
```

Then in the portal: **Settings → Keys** (add `ANTHROPIC_API_KEY` or `OPENAI_API_KEY`) → **Start a project**.

| Command | What it does |
|---|---|
| `specloom start` | Portal + API + worker on one port (`--port`, `--host`, `--no-browser`) |
| `specloom init` | Create `~/.specloom` (config, editable company packs, admin token) and build the sandbox image |
| `specloom doctor` | Check Python, git, Docker, the sandbox image, keys and ports |
| `specloom signin` | Print the admin sign-in link again |
| `specloom sandbox build` | Rebuild the locked-down image agents run in (`--with-cli azure|aws|gcloud`) |
| `specloom worker` | Run an extra worker (with a shared PostgreSQL `DATABASE_URL`) |

Products are created in `~/SpecLoomProjects/<name>`, each its own Git repository with no SpecLoom code in it.
Company rules (stack, guardrails, approvals, playbooks) live in `~/.specloom/packs` — edit them to fit your company.

Docker instead of Python: `npx spec-loom up`. Docs: https://github.com/girish2408/spec-loom
