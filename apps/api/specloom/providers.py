"""Model-provider policy: which AI providers a company's code may be sent to (docs/specs/enterprise.md §Models).

The provider is derived from how the harness is configured, not from what anyone claims:
    claude_code  anthropic | bedrock (CLAUDE_CODE_USE_BEDROCK) | vertex (CLAUDE_CODE_USE_VERTEX)
    codex        openai | azure-openai (OPENAI_BASE_URL on *.openai.azure.com) | local (private/localhost URL)
    generic      local (localhost / private network: Ollama, vLLM, LM Studio) | azure-openai | openai-compatible
    simulated    none (nothing leaves the machine)

Policy: Org Profile `models.allowed_providers` (and, per company, the tenant's own profile). Empty = any. A project
whose harness resolves to a provider outside the list is refused at creation, and again before every task.
"""

from __future__ import annotations

import ipaddress
import os
import socket
from typing import Any
from urllib.parse import urlparse


def _private(url: str) -> bool:
    host = urlparse(url).hostname or ""
    if host in ("localhost", "ollama", "vllm", "host.docker.internal") or host.endswith((".local", ".internal",
                                                                                        ".svc", ".cluster.local")):
        return True
    try:
        addr = ipaddress.ip_address(host)
    except ValueError:
        try:
            addr = ipaddress.ip_address(socket.gethostbyname(host))
        except (OSError, ValueError):
            return False
    return addr.is_private or addr.is_loopback


def provider(harness_id: str, env: dict[str, str] | None = None) -> str:
    env = env if env is not None else dict(os.environ)
    if harness_id == "simulated":
        return "none"
    if harness_id == "claude_code":
        if env.get("CLAUDE_CODE_USE_BEDROCK"):
            return "bedrock"
        if env.get("CLAUDE_CODE_USE_VERTEX"):
            return "vertex"
        base = env.get("ANTHROPIC_BASE_URL", "")
        return "local" if base and _private(base) else "anthropic"
    base = env.get("OPENAI_BASE_URL" if harness_id == "codex" else "GENERIC_BASE_URL", "")
    if base and _private(base):
        return "local"
    host = (urlparse(base).hostname or "").lower()
    if host.endswith((".openai.azure.com", ".cognitiveservices.azure.com")):
        return "azure-openai"
    if harness_id == "codex":
        return "openai"
    return "openai-compatible"


def check(harness_id: str, org: dict[str, Any], env: dict[str, str] | None = None) -> str | None:
    """None when allowed, else the reason it is refused."""
    allowed = [str(p).lower() for p in (org.get("models") or {}).get("allowed_providers") or []]
    actual = provider(harness_id, env)
    if not allowed or actual == "none" or actual in allowed:
        return None
    return (f"Harness '{harness_id}' sends code to '{actual}', which this organisation does not allow "
            f"(allowed: {', '.join(allowed)}). Use another harness, or route the model through an allowed provider "
            "(e.g. Bedrock, Vertex, Azure OpenAI or a local model).")
