"""Task sandboxes and credential scoping (enterprise.md §1).

Every command an agent harness or a gate runs goes through `Sandbox.run()`:
  - mode `docker` (default in compose): one throw-away, locked-down container per command
  - mode `local`: a subprocess on the worker with a *minimal* environment (development only; shown as insecure)
In both modes the process receives only the environment variables its scope allows.
"""

from __future__ import annotations

import asyncio
import os
import re
import uuid
from collections.abc import Awaitable, Callable
from dataclasses import dataclass, field
from pathlib import Path

OnLine = Callable[[str], Awaitable[None]]

# What each kind of work may see. Values are env var names (never values).
MODEL_ENV: dict[str, list[str]] = {
    "claude_code": ["ANTHROPIC_API_KEY", "CLAUDE_CODE_OAUTH_TOKEN", "ANTHROPIC_BASE_URL", "CLAUDE_MODEL",
                    "CLAUDE_MODEL_FRONTIER", "CLAUDE_MODEL_STANDARD", "CLAUDE_MODEL_CHEAP", "CLAUDE_MAX_TURNS",
                    # Route through the customer's own cloud (data residency)
                    "CLAUDE_CODE_USE_BEDROCK", "CLAUDE_CODE_USE_VERTEX", "AWS_BEARER_TOKEN_BEDROCK",
                    "ANTHROPIC_VERTEX_PROJECT_ID", "CLOUD_ML_REGION"],
    "codex": ["OPENAI_API_KEY", "OPENAI_BASE_URL", "CODEX_MODEL", "CODEX_MODEL_FRONTIER", "CODEX_MODEL_STANDARD",
              "CODEX_MODEL_CHEAP"],
}
# Bedrock via IAM keys needs AWS_* in the model scope; only when explicitly enabled.
BEDROCK_IAM_ENV = ["AWS_ACCESS_KEY_ID", "AWS_SECRET_ACCESS_KEY", "AWS_SESSION_TOKEN", "AWS_REGION"]
BASE_ENV = ["PATH", "LANG", "LC_ALL", "TZ", "HTTP_PROXY", "HTTPS_PROXY", "NO_PROXY", "http_proxy", "https_proxy",
            "no_proxy", "SSL_CERT_FILE", "NODE_EXTRA_CA_CERTS", "REQUESTS_CA_BUNDLE"]


def deploy_env(cloud: dict) -> list[str]:
    """A cloud's deploy identity. `<VAR>` may be supplied as `DEPLOY_<VAR>` to keep it separate from admin keys."""
    names = list(cloud.get("credentials", []))
    if cloud.get("id") == "aws":
        names += ["AWS_SESSION_TOKEN"]
    return names + ["EXPO_TOKEN"]


def scoped_env(names: list[str]) -> dict[str, str]:
    env: dict[str, str] = {}
    for name in names:
        value = os.environ.get(f"DEPLOY_{name}") or os.environ.get(name)
        if value:
            env[name] = value
    return env


def model_env(harness_id: str) -> list[str]:
    names = list(MODEL_ENV.get(harness_id, []))
    if harness_id == "claude_code" and os.environ.get("CLAUDE_CODE_USE_BEDROCK") and not os.environ.get(
        "AWS_BEARER_TOKEN_BEDROCK"
    ):
        names += BEDROCK_IAM_ENV
    return names


@dataclass
class Mount:
    host: Path
    target: str
    read_only: bool = True


@dataclass
class Sandbox:
    mode: str = field(default_factory=lambda: os.environ.get("SPECLOOM_SANDBOX", "local"))
    image: str = field(default_factory=lambda: os.environ.get("SPECLOOM_SANDBOX_IMAGE", "specloom-sandbox:latest"))
    network: str = field(default_factory=lambda: os.environ.get("SPECLOOM_SANDBOX_NETWORK", "bridge"))
    memory: str = field(default_factory=lambda: os.environ.get("SPECLOOM_SANDBOX_MEMORY", "4g"))
    cpus: str = field(default_factory=lambda: os.environ.get("SPECLOOM_SANDBOX_CPUS", "2"))

    @property
    def secure(self) -> bool:
        return self.mode == "docker"

    # ---------------------------------------------------------------- paths

    @staticmethod
    def host_path(path: Path) -> str:
        """Translate a worker-container path to the Docker host path (SPECLOOM_PATH_MAP=/workspace=/abs/host;...)."""
        text = str(path)
        for pair in filter(None, os.environ.get("SPECLOOM_PATH_MAP", "").split(";")):
            inside, _, outside = pair.partition("=")
            if inside and outside and (text == inside or text.startswith(inside.rstrip("/") + "/")):
                return outside.rstrip("/") + text[len(inside.rstrip("/")):]
        return text

    def visible(self, path: Path, workdir: Path, mounts: list[Mount]) -> str:
        """How the sandboxed process sees `path`."""
        if self.mode != "docker":
            return str(path)
        if path == workdir:
            return "/work"
        for m in mounts:
            if path == m.host:
                return m.target
        return str(path)

    # ---------------------------------------------------------------- command line

    def docker_argv(self, argv: list[str], workdir: Path, env: dict[str, str], mounts: list[Mount],
                    name: str) -> list[str]:
        args = [
            "docker", "run", "--rm", "--name", name, "--init",
            "--user", "10001:10001", "--cap-drop", "ALL", "--security-opt", "no-new-privileges",
            "--read-only", "--tmpfs", "/tmp:rw,exec,size=2g", "--tmpfs", "/home/sandbox:rw,exec,size=2g",
            "--pids-limit", "1024", "--memory", self.memory, "--cpus", self.cpus,
            "--network", self.network, "--add-host", "host.docker.internal:host-gateway",
            "-e", "HOME=/home/sandbox", "-w", "/work",
            "-v", f"{self.host_path(workdir)}:/work:rw",
        ]
        for m in mounts:
            args += ["-v", f"{self.host_path(m.host)}:{m.target}:{'ro' if m.read_only else 'rw'}"]
        for key in sorted(env):
            args += ["-e", key]  # value is taken from the docker client's environment, never put on argv
        return args + [self.image, *argv]

    # ---------------------------------------------------------------- run

    async def run(
        self, argv: list[str] | str, workdir: Path, env_names: list[str] | None = None,
        mounts: list[Mount] | None = None, timeout: int = 1800, on_line: OnLine | None = None,
        label: str = "task",
    ) -> tuple[int, str]:
        """Run a command (list, or a shell string) with only `env_names` exposed. Returns (exit code, output)."""
        mounts = mounts or []
        secret_env = scoped_env(env_names or [])
        command = ["sh", "-lc", argv] if isinstance(argv, str) else list(argv)
        base = {k: os.environ[k] for k in BASE_ENV if k in os.environ}
        if self.mode == "docker":
            name = f"specloom-{re.sub(r'[^a-z0-9-]', '-', label.lower())[:40]}-{uuid.uuid4().hex[:6]}"
            full = self.docker_argv(command, workdir, secret_env, mounts, name)
            proc_env = {**base, **secret_env}
            for key in ("DOCKER_HOST", "DOCKER_CONFIG", "DOCKER_CERT_PATH", "DOCKER_TLS_VERIFY"):
                if key in os.environ:
                    proc_env[key] = os.environ[key]
            cwd = None
        else:
            name = None
            full = command
            proc_env = {**base, **secret_env, "HOME": os.environ.get("SPECLOOM_SANDBOX_HOME", os.environ.get("HOME", "/tmp"))}
            cwd = str(workdir)
        proc = await asyncio.create_subprocess_exec(
            *full, cwd=cwd, env=proc_env, stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.STDOUT,
        )
        lines: list[str] = []

        async def pump() -> None:
            assert proc.stdout is not None
            async for raw in proc.stdout:
                line = raw.decode("utf-8", errors="replace").rstrip()
                lines.append(line)
                if len(lines) > 4000:
                    del lines[:1000]
                if on_line and line:
                    await on_line(line)

        try:
            await asyncio.wait_for(pump(), timeout=timeout)
            code = await proc.wait()
        except (TimeoutError, asyncio.CancelledError) as exc:
            proc.kill()
            if name:
                await _docker_kill(name)
            if isinstance(exc, asyncio.CancelledError):
                raise
            return 124, "\n".join(lines[-200:]) + f"\n[sandbox] timed out after {timeout}s"
        return code, "\n".join(lines)


async def _docker_kill(name: str) -> None:
    proc = await asyncio.create_subprocess_exec("docker", "rm", "-f", name, stdout=asyncio.subprocess.DEVNULL,
                                                stderr=asyncio.subprocess.DEVNULL)
    await proc.wait()


def get_sandbox() -> Sandbox:
    return Sandbox()
