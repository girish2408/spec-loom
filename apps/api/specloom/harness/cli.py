"""CLI-based harnesses: Claude Code (headless) and OpenAI Codex (exec mode)."""

from __future__ import annotations

import asyncio
import json
import os
import shutil
from pathlib import Path

from .base import Emit, TaskEnvelope, TaskResult, render_prompt

TIMEOUT_S = int(os.environ.get("SPECLOOM_TASK_TIMEOUT_S", "2400"))


async def _stream(cmd: list[str], cwd: Path, emit: Emit, on_line) -> int:
    proc = await asyncio.create_subprocess_exec(
        *cmd, cwd=str(cwd), stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.STDOUT,
        env={**os.environ},
    )
    assert proc.stdout is not None

    async def pump() -> None:
        assert proc.stdout is not None
        async for raw in proc.stdout:
            line = raw.decode("utf-8", errors="replace").rstrip()
            if line:
                await on_line(line)

    try:
        await asyncio.wait_for(pump(), timeout=TIMEOUT_S)
        return await proc.wait()
    except TimeoutError:
        proc.kill()
        await emit("error", f"Task timed out after {TIMEOUT_S}s")
        return 124
    except asyncio.CancelledError:
        proc.kill()
        raise


class ClaudeCodeHarness:
    id = "claude_code"
    label = "Claude Code (headless)"

    def available(self) -> tuple[bool, str]:
        if not shutil.which("claude"):
            return False, "`claude` CLI not installed in the API container"
        if not (os.environ.get("ANTHROPIC_API_KEY") or os.environ.get("CLAUDE_CODE_OAUTH_TOKEN")):
            return False, "Set ANTHROPIC_API_KEY in .env"
        return True, "Ready"

    def _model(self, tier: str) -> str | None:
        return os.environ.get(f"CLAUDE_MODEL_{tier.upper()}") or os.environ.get("CLAUDE_MODEL")

    async def run(self, task: TaskEnvelope, workdir: Path, emit: Emit) -> TaskResult:
        cmd = [
            "claude", "-p", render_prompt(task),
            "--output-format", "stream-json", "--verbose",
            "--permission-mode", "acceptEdits",
            "--allowedTools", "Read,Write,Edit,MultiEdit,Glob,Grep,Bash,TodoWrite",
            "--max-turns", os.environ.get("CLAUDE_MAX_TURNS", "60"),
        ]
        if model := self._model(task.tier):
            cmd += ["--model", model]
        for extra in task.extra_dirs:
            cmd += ["--add-dir", str(extra)]
        state = {"cost": 0.0, "result": "", "is_error": False}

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

        code = await _stream(cmd, workdir, emit, on_line)
        ok = code == 0 and not state["is_error"]
        return TaskResult(ok=ok, summary=(state["result"] or f"exit code {code}")[:4000], cost_usd=state["cost"])


class CodexHarness:
    id = "codex"
    label = "OpenAI Codex (exec)"

    def available(self) -> tuple[bool, str]:
        if not shutil.which("codex"):
            return False, "`codex` CLI not installed in the API container"
        if not os.environ.get("OPENAI_API_KEY"):
            return False, "Set OPENAI_API_KEY in .env"
        return True, "Ready"

    async def run(self, task: TaskEnvelope, workdir: Path, emit: Emit) -> TaskResult:
        cmd = ["codex", "exec", "--json", "--sandbox", "workspace-write", "--skip-git-repo-check",
               "--cd", str(workdir)]
        if model := os.environ.get(f"CODEX_MODEL_{task.tier.upper()}") or os.environ.get("CODEX_MODEL"):
            cmd += ["--model", model]
        cmd.append(render_prompt(task))
        last = {"text": ""}

        async def on_line(line: str) -> None:
            try:
                msg = json.loads(line)
            except json.JSONDecodeError:
                await emit("debug", line[:500])
                return
            text = msg.get("msg", {}).get("message") or msg.get("item", {}).get("text") or ""
            if text:
                last["text"] = text
                await emit("info", str(text)[:600])

        code = await _stream(cmd, workdir, emit, on_line)
        return TaskResult(ok=code == 0, summary=(last["text"] or f"exit code {code}")[:4000])
