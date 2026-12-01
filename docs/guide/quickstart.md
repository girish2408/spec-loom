# Quick start

You need Docker running (Docker Desktop on macOS/Windows) and 8 GB of free memory.

## Option A — pip from the latest release (recommended)
```bash
python3 -m venv ~/specloom-env && source ~/specloom-env/bin/activate
pip install "https://github.com/girish2408/spec-loom/releases/download/v0.7.0/spec_loom-0.7.0-py3-none-any.whl"
specloom init           # writes ~/.specloom/.env with a single-use setup token and builds the sandbox image
specloom start          # opens the portal and signs you in
```
(Once SpecLoom is on PyPI: `pipx install spec-loom`.)

## Option B — npm (after the npm release; no Python needed)
```bash
npx spec-loom up        # pulls the images, writes ~/.specloom/.env, prints a one-time sign-in link
```

## Option C — from source
```bash
git clone https://github.com/girish2408/spec-loom.git && cd spec-loom
cp .env.example .env    # set SPECLOOM_BOOTSTRAP_ADMIN_TOKEN and SPECLOOM_SECRET_KEY to long random strings
docker compose up --build
```
Open <http://localhost:3000> and paste the setup token. It is **single-use**: SpecLoom swaps it for your personal
admin token, which the browser keeps. Create tokens for colleagues in **Settings → Access tokens**.

## Your first product
1. **Sign in a coding agent.** Any one of these is enough:
   - **Claude subscription:** run `claude setup-token`, then add the token as `CLAUDE_CODE_OAUTH_TOKEN` in **Settings → Keys**.
   - **Claude Code already signed in on this computer:** works as-is when agents run locally (no Docker).
   - **ChatGPT:** run `codex login` on this computer.
   - **Google:** run `gemini` and choose Login with Google.
   - **GitHub Copilot:** run `copilot login`.
   - **Cursor:** run `agent login`.
   - **Or add a key in Settings → Keys:** `ANTHROPIC_API_KEY`, `OPENAI_API_KEY`, `GEMINI_API_KEY`, `COPILOT_GITHUB_TOKEN` or `CURSOR_API_KEY`.

   `specloom doctor` lists every option and shows which one is active. Details: [Agent sign-in](../specs/signin.md).
2. **Start a project → New idea**. Describe who uses it and what matters most; list the main features.
3. Pick **Deploy to: This computer** and tick **I will choose the cloud later**.
4. Harness **Simulated** shows the whole flow for free; **Claude Code** builds it for real.
5. Approve the spec, watch the board, approve the release, open the app on `localhost:8080–8089`.

Scan any folder with the same security toolchain: `specloom scan ./my-app`.
