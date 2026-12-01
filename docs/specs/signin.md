# Signing in to the coding agents

Every agent can be signed in more than one way (`specloom/signin.py`). `specloom doctor`, the portal
(**Settings → Coding agents and how to sign in**) and `GET /meta` show which method is active. Any one method is
enough.

| Agent | Token methods (work everywhere, incl. Docker sandbox and CI) | Sign-in on this computer (local agents only) |
|---|---|---|
| Claude Code | Claude subscription token (`claude setup-token` → `CLAUDE_CODE_OAUTH_TOKEN`) · Anthropic API key · Amazon Bedrock · Google Vertex AI | `claude` /login |
| OpenAI Codex | `CODEX_API_KEY` or `OPENAI_API_KEY` | ChatGPT sign-in (`codex login`, or `--device-auth` on a server) |
| Gemini CLI | `GEMINI_API_KEY` · Vertex AI (`GOOGLE_GENAI_USE_VERTEXAI`, project, service account) | Login with Google (Google AI Pro/Ultra, Code Assist) |
| GitHub Copilot CLI | `COPILOT_GITHUB_TOKEN` (fine-grained PAT with *Copilot Requests*) | `copilot login` |
| Cursor CLI | `CURSOR_API_KEY` (Dashboard → Integrations → User API Keys) | `agent login` |
| Generic | any OpenAI-compatible endpoint (`GENERIC_BASE_URL` + `GENERIC_API_KEY`): OpenRouter, Azure OpenAI, vLLM, Ollama | — |

## Tokens

Tokens are added in **Settings → Keys**, where they are sealed so that only the worker can read them, or in `.env`.
Each agent sees only its own variables.

## Sign-in on this computer

This works when agents run as local processes (`SPECLOOM_SANDBOX=local`, or Docker not installed). The agent gets
your `HOME` and uses its own login.

SpecLoom detects the login files it can see:

- `~/.claude/.credentials.json`
- `~/.codex/auth.json`
- `~/.gemini/oauth_creds.json`
- `~/.copilot/config.json`
- `~/.cursor/cli-config.json`

On macOS and Windows these logins often live in the system keychain instead. Declare them with
`SPECLOOM_CLI_LOGIN=claude_code,codex,…`. The Docker sandbox never sees logins on the host, so use a token there.

Only `COPILOT_GITHUB_TOKEN` counts as a Copilot sign-in. A general `GH_TOKEN` often has no Copilot access.

## Maturity

Gemini CLI, GitHub Copilot CLI and Cursor CLI are **experimental adapters**. They are built from each vendor's
documented headless flags:

| Agent | Command |
|---|---|
| Gemini CLI | `gemini -p … --approval-mode yolo --output-format json` |
| GitHub Copilot CLI | `copilot -p … -s --allow-all-tools --no-ask-user`, with the sandbox guard as `--deny-tool` |
| Cursor CLI | `agent -p --force --output-format text` |

They count as verified once they pass the harness-parity benchmark.
