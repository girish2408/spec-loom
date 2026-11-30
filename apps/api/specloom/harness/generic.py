"""Generic harness: a minimal tool-using agent loop over any OpenAI-compatible chat endpoint.

This is how models without their own coding CLI (Azure OpenAI deployments, Ollama, Phi, vLLM) run in SpecLoom.
Tools are restricted to the task's owned paths.
"""

from __future__ import annotations

import fnmatch
import json
import os
from pathlib import Path

import httpx

from .base import Emit, TaskEnvelope, TaskResult, render_prompt

TOOLS = [
    {"type": "function", "function": {
        "name": "list_files", "description": "List files under a directory of the product (relative path).",
        "parameters": {"type": "object", "properties": {"path": {"type": "string"}}, "required": ["path"]}}},
    {"type": "function", "function": {
        "name": "read_file", "description": "Read a text file of the product (relative path).",
        "parameters": {"type": "object", "properties": {"path": {"type": "string"}}, "required": ["path"]}}},
    {"type": "function", "function": {
        "name": "write_file", "description": "Create or overwrite a file. Only paths you own are allowed.",
        "parameters": {"type": "object", "properties": {"path": {"type": "string"}, "content": {"type": "string"}},
                       "required": ["path", "content"]}}},
]


def _owned(rel: str, owns: list[str]) -> bool:
    return any(fnmatch.fnmatch(rel, pattern) or rel == pattern for pattern in owns)


class GenericHarness:
    id = "generic"
    label = "Generic OpenAI-compatible model"

    def available(self) -> tuple[bool, str]:
        missing = [v for v in ("GENERIC_BASE_URL", "GENERIC_MODEL") if not os.environ.get(v)]
        if missing:
            return False, f"Set {', '.join(missing)} in .env"
        return True, f"Ready ({os.environ['GENERIC_MODEL']})"

    async def run(self, task: TaskEnvelope, workdir: Path, emit: Emit) -> TaskResult:
        from ..sandbox import scoped_env

        cfg = scoped_env(["GENERIC_BASE_URL", "GENERIC_MODEL", "GENERIC_API_KEY"], task.tenant)  # tenant's own first
        if not cfg.get("GENERIC_BASE_URL") or not cfg.get("GENERIC_MODEL"):
            return TaskResult(False, "GENERIC_BASE_URL and GENERIC_MODEL are not set for this organisation")
        base = cfg["GENERIC_BASE_URL"].rstrip("/")
        headers = {"Content-Type": "application/json"}
        if key := cfg.get("GENERIC_API_KEY"):
            headers["Authorization"] = f"Bearer {key}"
            headers["api-key"] = key  # Azure OpenAI style
        price_in = float(os.environ.get("GENERIC_PRICE_IN_PER_MTOK", "0"))
        price_out = float(os.environ.get("GENERIC_PRICE_OUT_PER_MTOK", "0"))
        messages: list[dict] = [{"role": "user", "content": render_prompt(task)}]
        written: list[str] = []
        cost = 0.0
        root = workdir.resolve()
        async with httpx.AsyncClient(timeout=300) as client:
            for _ in range(int(os.environ.get("GENERIC_MAX_STEPS", "40"))):
                resp = await client.post(
                    f"{base}/chat/completions", headers=headers,
                    json={"model": (task.params or {}).get("model_pin") or cfg["GENERIC_MODEL"], "messages": messages,
                          "tools": TOOLS},
                )
                resp.raise_for_status()
                data = resp.json()
                usage = data.get("usage") or {}
                cost += usage.get("prompt_tokens", 0) / 1e6 * price_in + usage.get("completion_tokens", 0) / 1e6 * price_out
                choice = data["choices"][0]["message"]
                messages.append(choice)
                calls = choice.get("tool_calls") or []
                if not calls:
                    return TaskResult(ok=True, summary=(choice.get("content") or "done")[:4000], cost_usd=cost,
                                      files_changed=written)
                for call in calls:
                    name = call["function"]["name"]
                    args = json.loads(call["function"].get("arguments") or "{}")
                    rel = str(args.get("path", "")).lstrip("/")
                    target = (root / rel).resolve()
                    if root not in target.parents and target != root:
                        output = "error: path escapes the product folder"
                    elif name == "list_files":
                        output = "\n".join(str(p.relative_to(root)) for p in target.rglob("*")
                                           if p.is_file() and ".git" not in p.parts)[:20000] if target.exists() else ""
                    elif name == "read_file":
                        output = target.read_text("utf-8", errors="replace")[:50000] if target.is_file() else "not found"
                    elif name == "write_file":
                        if not _owned(rel, task.owns):
                            output = f"error: you do not own {rel}"
                        else:
                            target.parent.mkdir(parents=True, exist_ok=True)
                            target.write_text(str(args.get("content", "")), encoding="utf-8")
                            written.append(rel)
                            output = "ok"
                            await emit("info", f"wrote {rel}")
                    else:
                        output = f"error: unknown tool {name}"
                    messages.append({"role": "tool", "tool_call_id": call["id"], "content": output})
        return TaskResult(ok=False, summary="Stopped: step limit reached", cost_usd=cost, files_changed=written)
