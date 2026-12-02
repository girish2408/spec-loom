"""CLI-based harnesses: Claude Code, OpenAI Codex, Gemini CLI, GitHub Copilot CLI and Cursor CLI, run headless inside
the task sandbox. Every sign-in option each agent supports is described in specloom/signin.py."""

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
        from .. import signin

        if not _cli_available("claude"):
            return False, "`claude` CLI not installed (use the sandbox image or install it on the worker)"
        return signin.first_ready(self.id)

    def _model(self, tier: str) -> str | None:
        """Tier → model. Without settings the tiers still route (Opus for architecture/threat model, Sonnet for
        building, Haiku for docs) instead of running every task on the CLI's default, usually the priciest model.
        SPECLOOM_CLAUDE_TIERS=off uses the CLI default for everything."""
        chosen = os.environ.get(f"CLAUDE_MODEL_{tier.upper()}") or os.environ.get("CLAUDE_MODEL")
        if chosen or os.environ.get("SPECLOOM_CLAUDE_TIERS") == "off":
            return chosen
        return CLAUDE_TIER_DEFAULTS.get(tier)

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
        from .. import signin

        if not _cli_available("codex"):
            return False, "`codex` CLI not installed (use the sandbox image or install it on the worker)"
        return signin.first_ready(self.id)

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


CLAUDE_TIER_DEFAULTS = {"frontier": "opus", "standard": "sonnet", "cheap": "haiku"}  # Claude Code model aliases


class _PromptCliHarness:
    """Shared runner for agents with a one-shot headless mode (`<cli> -p "<prompt>" …`) and JSON or text output.

    Added from each vendor's documented headless flags; marked experimental until run live in SpecLoom's own
    benchmark (benchmarks/run.py --harness <id>)."""

    id = ""
    label = ""
    cli = ""
    model_env = ""
    experimental = True

    def available(self) -> tuple[bool, str]:
        from .. import signin

        if not _cli_available(self.cli):
            return False, f"`{self.cli}` CLI not installed on the worker"
        ok, note = signin.first_ready(self.id)
        return ok, note + (" · experimental adapter" if ok and self.experimental else "")

    def argv(self, prompt: str, model: str | None, task: TaskEnvelope, visible: list[str]) -> list[str]:
        raise NotImplementedError

    def _model(self, task: TaskEnvelope) -> str | None:
        return ((task.params or {}).get("model_pin") or os.environ.get(f"{self.model_env}_{task.tier.upper()}")
                or os.environ.get(self.model_env))

    async def run(self, task: TaskEnvelope, workdir: Path, emit: Emit) -> TaskResult:
        sandbox = get_sandbox()
        mounts = _mounts(task)
        visible = [sandbox.visible(Path(p), workdir, mounts) for p in task.extra_dirs]
        argv = self.argv(render_prompt(task, visible_dirs=visible), self._model(task), task, visible)
        state: dict[str, Any] = {"text": ""}

        async def on_line(line: str) -> None:
            text = line.strip()
            try:
                msg = json.loads(text)
                text = str(msg.get("response") or msg.get("result") or msg.get("text") or "")
            except (json.JSONDecodeError, AttributeError):
                pass
            if text:
                state["text"] = text
                await emit("info", text[:600])

        code, out = await sandbox.run(argv, workdir, env_names=model_env(self.id) + task.credentials, mounts=mounts,
                                      docker=_docker(task), tenant=task.tenant,
                                      timeout=TIMEOUT_S, on_line=on_line, label=task.node_key)
        ok = code == 0
        summary = state["text"] or (out[-1500:] if not ok else f"exit code {code}")
        return TaskResult(ok=ok, summary=summary[:4000], cost_usd=0.0)


class GeminiHarness(_PromptCliHarness):
    id, label, cli, model_env = "gemini", "Gemini CLI (headless)", "gemini", "GEMINI_MODEL"

    def argv(self, prompt: str, model: str | None, task: TaskEnvelope, visible: list[str]) -> list[str]:
        argv = ["gemini", "-p", prompt, "--approval-mode", "yolo", "--output-format", "json"]
        if model:
            argv += ["-m", model]
        if visible:
            argv += ["--include-directories", ",".join(visible)]
        return argv


class CopilotHarness(_PromptCliHarness):
    id, label, cli, model_env = "copilot", "GitHub Copilot CLI (programmatic)", "copilot", "COPILOT_MODEL"

    def argv(self, prompt: str, model: str | None, task: TaskEnvelope, visible: list[str]) -> list[str]:
        argv = ["copilot", "-p", prompt, "-s", "--allow-all-tools", "--no-ask-user"]
        for d in visible:
            argv += ["--add-dir", d]
        for rule in guard_rules(task):  # deny rules win over --allow-all-tools
            argv += ["--deny-tool", f"shell({rule})"]
        if model:
            argv += ["--model", model]
        return argv


class CursorHarness(_PromptCliHarness):
    id, label, cli, model_env = "cursor", "Cursor CLI (headless)", "agent", "CURSOR_MODEL"

    def argv(self, prompt: str, model: str | None, task: TaskEnvelope, visible: list[str]) -> list[str]:
        argv = ["agent", "-p", "--force", "--output-format", "text"]
        if model:
            argv += ["--model", model]
        return [*argv, prompt]
