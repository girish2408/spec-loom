"""CLI-based harnesses: Claude Code (headless) and OpenAI Codex (exec mode). Both run inside the task sandbox."""

from __future__ import annotations

import json
import os
import shutil
from pathlib import Path
from typing import Any

from ..sandbox import Mount, get_sandbox, model_env
from .base import Emit, TaskEnvelope, TaskResult, render_prompt

TIMEOUT_S = int(os.environ.get("SPECLOOM_TASK_TIMEOUT_S", "2400"))


def _docker(task: TaskEnvelope):
    from ..sandbox import docker_access

    return docker_access() if task.docker_access else None


def _mounts(task: TaskEnvelope) -> list[Mount]:
    return [Mount(host=Path(p), target=f"/source{i}" if i else "/source") for i, p in enumerate(task.extra_dirs)]


def _cli_available(cli: str) -> bool:
    # In docker mode the CLI lives in the sandbox image, not on the worker.
    return get_sandbox().mode == "docker" or shutil.which(cli) is not None


def guard_rules(task: TaskEnvelope) -> list[str]:
    """Sandbox guard policy from the guardrail pack (sandbox_guard): commands an agent may never run."""
    guard = (task.guardrails or {}).get("sandbox_guard") or {}
    rules = list(guard.get("deny") or [])
    if not getattr(task, "docker_access", None):
        rules += list(guard.get("deny_without_deploy_access") or [])
    return [str(r) for r in rules]


class ClaudeCodeHarness:
    id = "claude_code"
    label = "Claude Code (headless)"

    def available(self) -> tuple[bool, str]:
        if not _cli_available("claude"):
            return False, "`claude` CLI not installed (use the sandbox image or install it on the worker)"
        if os.environ.get("CLAUDE_CODE_USE_BEDROCK"):
            return True, "Ready (via Amazon Bedrock)"
        if os.environ.get("CLAUDE_CODE_USE_VERTEX"):
            return True, "Ready (via Google Vertex AI)"
        if not (os.environ.get("ANTHROPIC_API_KEY") or os.environ.get("CLAUDE_CODE_OAUTH_TOKEN")):
            return False, "Set ANTHROPIC_API_KEY, or CLAUDE_CODE_USE_BEDROCK / CLAUDE_CODE_USE_VERTEX, in .env"
        return True, "Ready"

    def _model(self, tier: str) -> str | None:
        return os.environ.get(f"CLAUDE_MODEL_{tier.upper()}") or os.environ.get("CLAUDE_MODEL")

    async def run(self, task: TaskEnvelope, workdir: Path, emit: Emit) -> TaskResult:
        sandbox = get_sandbox()
        mounts = _mounts(task)
        visible = [sandbox.visible(Path(p), workdir, mounts) for p in task.extra_dirs]
        argv = [
            "claude", "-p", render_prompt(task, visible_dirs=visible),
            "--output-format", "stream-json", "--verbose",
            "--permission-mode", "acceptEdits",
            "--allowedTools", "Read,Write,Edit,MultiEdit,Glob,Grep,Bash,TodoWrite",
            "--max-turns", os.environ.get("CLAUDE_MAX_TURNS", "60"),
        ]
        if model := (task.params or {}).get("model_pin") or self._model(task.tier):  # pinned model wins
            argv += ["--model", model]
        for v in visible:
            argv += ["--add-dir", v]
        if denied := guard_rules(task):
            argv += ["--disallowedTools", ",".join(denied)]
        state: dict[str, Any] = {"cost": 0.0, "result": "", "is_error": False}

        async def on_line(line: str) -> None:
            try:
                msg = json.loads(line)
            except json.JSONDecodeError:
                await emit("debug", line[:500])
                return
            kind = msg.get("type")
            if kind == "assistant":
                for block in msg.get("message", {}).get("content", []):
                    if block.get("type") == "text" and block.get("text", "").strip():
                        await emit("info", block["text"].strip()[:600])
                    elif block.get("type") == "tool_use":
                        target = block.get("input", {}).get("file_path") or block.get("input", {}).get("command", "")
                        await emit("debug", f"{block.get('name')} {str(target)[:200]}")
            elif kind == "result":
                state["cost"] = float(msg.get("total_cost_usd") or 0.0)
                state["result"] = str(msg.get("result") or "")
                state["is_error"] = bool(msg.get("is_error"))

        code, out = await sandbox.run(argv, workdir, env_names=model_env(self.id) + task.credentials, mounts=mounts,
                                      docker=_docker(task), tenant=task.tenant,
                                      timeout=TIMEOUT_S, on_line=on_line, label=task.node_key)
        ok = code == 0 and not state["is_error"]
        summary = state["result"] or (out[-1500:] if not ok else f"exit code {code}")
        return TaskResult(ok=ok, summary=summary[:4000], cost_usd=state["cost"])


def find_usage(obj: Any) -> tuple[int, int] | None:
    """Find token usage anywhere in a Codex JSON event (field names differ between Codex versions)."""
    if isinstance(obj, dict):
        keys = obj.keys()
        if {"input_tokens", "output_tokens"} <= set(keys):
            return int(obj.get("input_tokens") or 0), int(obj.get("output_tokens") or 0)
        for value in obj.values():
            found = find_usage(value)
            if found:
                return found
    elif isinstance(obj, list):
        for value in obj:
            found = find_usage(value)
            if found:
                return found
    return None


class CodexHarness:
    id = "codex"
    label = "OpenAI Codex (exec)"

    def available(self) -> tuple[bool, str]:
        if not _cli_available("codex"):
            return False, "`codex` CLI not installed (use the sandbox image or install it on the worker)"
        if not os.environ.get("OPENAI_API_KEY"):
            return False, "Set OPENAI_API_KEY in .env"
        return True, "Ready"

    async def run(self, task: TaskEnvelope, workdir: Path, emit: Emit) -> TaskResult:
        sandbox = get_sandbox()
        mounts = _mounts(task)
        visible = [sandbox.visible(Path(p), workdir, mounts) for p in task.extra_dirs]
        argv = ["codex", "exec", "--json", "--sandbox", "workspace-write", "--skip-git-repo-check",
                "--cd", sandbox.visible(workdir, workdir, mounts)]
        if model := ((task.params or {}).get("model_pin") or os.environ.get(f"CODEX_MODEL_{task.tier.upper()}")
                     or os.environ.get("CODEX_MODEL")):
            argv += ["--model", model]
        argv.append(render_prompt(task, visible_dirs=visible))
        state: dict[str, Any] = {"text": "", "tokens": None}

        async def on_line(line: str) -> None:
            try:
                msg = json.loads(line)
            except json.JSONDecodeError:
                await emit("debug", line[:500])
                return
            if usage := find_usage(msg):
                state["tokens"] = usage
            text = msg.get("msg", {}).get("message") or msg.get("item", {}).get("text") or ""
            if text:
                state["text"] = text
                await emit("info", str(text)[:600])

        code, out = await sandbox.run(argv, workdir, env_names=model_env(self.id) + task.credentials, mounts=mounts,
                                      docker=_docker(task), tenant=task.tenant,
                                      timeout=TIMEOUT_S, on_line=on_line, label=task.node_key)
        cost = 0.0
        if state["tokens"]:
            tin, tout = state["tokens"]
            cost = (tin * float(os.environ.get("CODEX_PRICE_IN_PER_MTOK", "0"))
                    + tout * float(os.environ.get("CODEX_PRICE_OUT_PER_MTOK", "0"))) / 1e6
        summary = state["text"] or (out[-1500:] if code else f"exit code {code}")
        return TaskResult(ok=code == 0, summary=summary[:4000], cost_usd=cost)
