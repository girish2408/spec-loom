"""Every way to sign in to each coding agent (docs/specs/signin.md).

Two kinds of method:
- **token** — a key or token SpecLoom passes to the agent as an environment variable (sealed in Settings → Keys or
  set in .env). Works everywhere, including the Docker sandbox and CI.
- **login** — the agent's own sign-in already done on this computer (`claude` /login, `codex login`, Gemini "Login
  with Google", `copilot login`, `agent login`). Works when agents run as local processes on the same machine
  (SPECLOOM_SANDBOX=local); the Docker sandbox never sees the host's login files.
"""

from __future__ import annotations

import os
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any


@dataclass(frozen=True)
class Method:
    id: str
    label: str
    kind: str  # token | login
    how: str
    env_any: tuple[str, ...] = ()       # token: any one of these is enough
    env_all: tuple[str, ...] = ()       # token: all of these are needed
    login_files: tuple[str, ...] = ()   # login: any of these exists (best effort; keychains can't be seen)
    billing: str = ""
    extra_env: tuple[str, ...] = field(default=())  # optional settings passed through with this method


METHODS: dict[str, list[Method]] = {
    "claude_code": [
        Method("subscription", "Claude subscription (Pro, Max, Team, Enterprise)", "token",
               "Run `claude setup-token` on your computer, then add the token as CLAUDE_CODE_OAUTH_TOKEN.",
               env_any=("CLAUDE_CODE_OAUTH_TOKEN",), billing="your Claude plan's usage"),
        Method("api_key", "Anthropic API key", "token",
               "Create a key at console.anthropic.com → API keys and add it as ANTHROPIC_API_KEY.",
               env_any=("ANTHROPIC_API_KEY",), billing="pay per token (Anthropic Console)"),
        Method("bedrock", "Amazon Bedrock (your AWS account)", "token",
               "Set CLAUDE_CODE_USE_BEDROCK=1 and AWS credentials (or AWS_BEARER_TOKEN_BEDROCK) with Bedrock access.",
               env_any=("CLAUDE_CODE_USE_BEDROCK",), billing="your AWS bill; data stays in your AWS region",
               extra_env=("AWS_REGION", "AWS_PROFILE", "AWS_BEARER_TOKEN_BEDROCK")),
        Method("vertex", "Google Vertex AI (your Google Cloud project)", "token",
               "Set CLAUDE_CODE_USE_VERTEX=1, ANTHROPIC_VERTEX_PROJECT_ID and CLOUD_ML_REGION.",
               env_any=("CLAUDE_CODE_USE_VERTEX",), billing="your Google Cloud bill",
               extra_env=("ANTHROPIC_VERTEX_PROJECT_ID", "CLOUD_ML_REGION")),
        Method("cli_login", "Claude Code already signed in on this computer", "login",
               "Run `claude` once and sign in (/login). SpecLoom uses that sign-in when agents run locally.",
               login_files=("~/.claude/.credentials.json",), billing="the signed-in account"),
    ],
    "codex": [
        Method("chatgpt", "ChatGPT sign-in (Plus, Pro, Business, Enterprise)", "login",
               "Run `codex login` on this computer (or `codex login --device-auth` on a server).",
               login_files=("~/.codex/auth.json",), billing="your ChatGPT plan's usage"),
        Method("api_key", "OpenAI API key", "token",
               "Create a key at platform.openai.com/api-keys and add it as CODEX_API_KEY or OPENAI_API_KEY.",
               env_any=("CODEX_API_KEY", "OPENAI_API_KEY"), billing="pay per token (OpenAI Platform)"),
    ],
    "gemini": [
        Method("google_login", "Google account (Google AI Pro/Ultra or Code Assist)", "login",
               "Run `gemini` once and choose Login with Google.",
               login_files=("~/.gemini/oauth_creds.json",), billing="your Google plan's quota",
               extra_env=("GOOGLE_CLOUD_PROJECT",)),
        Method("api_key", "Gemini API key", "token",
               "Create a key in Google AI Studio and add it as GEMINI_API_KEY.",
               env_any=("GEMINI_API_KEY",), billing="pay per token (Gemini API)"),
        Method("vertex", "Vertex AI (your Google Cloud project)", "token",
               "Set GOOGLE_GENAI_USE_VERTEXAI=true, GOOGLE_CLOUD_PROJECT, GOOGLE_CLOUD_LOCATION and a service "
               "account (GOOGLE_APPLICATION_CREDENTIALS) or GOOGLE_API_KEY.",
               env_all=("GOOGLE_GENAI_USE_VERTEXAI", "GOOGLE_CLOUD_PROJECT"), billing="your Google Cloud bill",
               extra_env=("GOOGLE_CLOUD_LOCATION", "GOOGLE_APPLICATION_CREDENTIALS", "GOOGLE_API_KEY")),
    ],
    "copilot": [
        Method("github_token", "GitHub token with Copilot (fine-grained PAT, 'Copilot Requests' permission)", "token",
               "Create a fine-grained personal access token with the Copilot Requests permission and add it as "
               "COPILOT_GITHUB_TOKEN. (The CLI also reads GH_TOKEN / GITHUB_TOKEN, but SpecLoom only counts a token "
               "named for Copilot, because a general GitHub token often has no Copilot access.)",
               env_any=("COPILOT_GITHUB_TOKEN",), billing="your Copilot plan's requests"),
        Method("cli_login", "Copilot CLI already signed in on this computer", "login",
               "Run `copilot login` once (use --host for GitHub Enterprise with data residency).",
               login_files=("~/.copilot/config.json",), billing="your Copilot plan's requests"),
    ],
    "cursor": [
        Method("api_key", "Cursor user API key", "token",
               "Cursor Dashboard → Integrations → User API Keys; add it as CURSOR_API_KEY.",
               env_any=("CURSOR_API_KEY",), billing="your Cursor plan"),
        Method("cli_login", "Cursor CLI already signed in on this computer", "login",
               "Run `agent login` once (same account as the Cursor editor).",
               login_files=("~/.cursor/cli-config.json", "~/.config/cursor/auth.json"), billing="your Cursor plan"),
    ],
    "generic": [
        Method("openai_compatible", "Any OpenAI-compatible endpoint (OpenRouter, Azure OpenAI, vLLM, Ollama…)",
               "token", "Set GENERIC_BASE_URL and GENERIC_API_KEY (and GENERIC_MODEL).",
               env_all=("GENERIC_BASE_URL",), billing="the endpoint's pricing", extra_env=("GENERIC_API_KEY",)),
    ],
}


def _local() -> bool:
    from .sandbox import get_sandbox

    return get_sandbox().mode != "docker"


def _declared_logins() -> set[str]:
    """SPECLOOM_CLI_LOGIN=claude_code,codex — say 'I signed in on this computer' where the login is in a keychain."""
    return {x.strip() for x in os.environ.get("SPECLOOM_CLI_LOGIN", "").split(",") if x.strip()}


def ready(harness: str, method: Method) -> tuple[bool, str]:
    if method.kind == "token":
        if method.env_all:
            missing = [e for e in method.env_all if not os.environ.get(e)]
            return (not missing, "set" if not missing else f"needs {', '.join(missing)}")
        found = [e for e in method.env_any if os.environ.get(e)]
        if found:
            from .secrets_store import WRONG_PLACE

            wrong = WRONG_PLACE.get(found[0])
            if wrong and os.environ.get(found[0], "").startswith(wrong[0]):
                return False, f"{found[0]} holds the wrong kind of credential. {wrong[1]}"
        return (bool(found), f"using {found[0]}" if found else f"needs {' or '.join(method.env_any)}")
    if not _local():
        return False, "sign-ins on this computer are not visible inside the Docker sandbox: use a token method"
    if harness in _declared_logins():
        return True, "signed in on this computer (declared in SPECLOOM_CLI_LOGIN)"
    for f in method.login_files:
        if Path(f).expanduser().is_file():
            return True, "signed in on this computer"
    return False, f"not signed in on this computer ({method.how.split('.')[0]})"


def status(harness: str) -> dict[str, Any]:
    rows = []
    for m in METHODS.get(harness, []):
        ok, note = ready(harness, m)
        rows.append({"id": m.id, "label": m.label, "kind": m.kind, "ready": ok, "note": note, "how": m.how,
                     "billing": m.billing, "env": list(m.env_any or m.env_all), "works_in_docker": m.kind == "token"})
    active = next((r for r in rows if r["ready"]), None)
    return {"harness": harness, "ready": active is not None, "active": active["id"] if active else None,
            "methods": rows}


def first_ready(harness: str) -> tuple[bool, str]:
    st = status(harness)
    if st["ready"]:
        m = next(r for r in st["methods"] if r["id"] == st["active"])
        return True, f"Ready — {m['label']} ({m['note']})"
    options = "; or ".join(r["how"] for r in st["methods"][:3])
    return False, f"Not signed in. {options}"


def env_names(harness: str) -> list[str]:
    """Every environment variable any sign-in method of this agent may need (names only)."""
    names: list[str] = []
    for m in METHODS.get(harness, []):
        names += [*m.env_any, *m.env_all, *m.extra_env]
    return list(dict.fromkeys(names))


def overview() -> list[dict[str, Any]]:
    return [status(h) for h in METHODS]
