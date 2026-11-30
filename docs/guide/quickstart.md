# Quick start

You need Docker running (Docker Desktop on macOS/Windows) and 8 GB of free memory.

## Option A — npm (no Python needed)
```bash
npx spec-loom up        # pulls the images, writes ~/.specloom/.env, prints a one-time sign-in link
```

## Option B — pip
```bash
pip install spec-loom
specloom init           # writes ~/.specloom/.env with a single-use setup token
specloom sandbox build  # builds the locked-down image the agents run in
specloom start          # opens the portal and signs you in
```

## Option C — from source
```bash
git clone https://github.com/girish2408/spec-loom.git && cd spec-loom
cp .env.example .env    # set SPECLOOM_BOOTSTRAP_ADMIN_TOKEN and SPECLOOM_SECRET_KEY to long random strings
docker compose up --build
```
Open <http://localhost:3000> and paste the setup token. It is **single-use**: SpecLoom swaps it for your personal
admin token, which the browser keeps. Create tokens for colleagues in **Settings → Access**.

## Your first product
1. **Settings → Keys**: add `ANTHROPIC_API_KEY` (or `CLAUDE_CODE_OAUTH_TOKEN` from `claude setup-token`).
2. **Start a project → New idea**. Describe who uses it and what matters most; list the main features.
3. Pick **Deploy to: This computer** and tick **I will choose the cloud later**.
4. Harness **Simulated** shows the whole flow for free; **Claude Code** builds it for real.
5. Approve the spec, watch the board, approve the release, open the app on `localhost:8080–8089`.

Scan any folder with the same security toolchain: `specloom scan ./my-app`.
