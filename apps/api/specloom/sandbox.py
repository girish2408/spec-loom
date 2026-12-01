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
    "codex": ["CODEX_API_KEY", "OPENAI_API_KEY", "OPENAI_BASE_URL", "CODEX_MODEL", "CODEX_MODEL_FRONTIER",
              "CODEX_MODEL_STANDARD", "CODEX_MODEL_CHEAP"],
    "gemini": ["GEMINI_API_KEY", "GOOGLE_GENAI_USE_VERTEXAI", "GOOGLE_CLOUD_PROJECT", "GOOGLE_CLOUD_LOCATION",
               "GOOGLE_APPLICATION_CREDENTIALS", "GOOGLE_API_KEY", "GEMINI_MODEL", "GEMINI_MODEL_FRONTIER",
               "GEMINI_MODEL_STANDARD", "GEMINI_MODEL_CHEAP"],
    "copilot": ["COPILOT_GITHUB_TOKEN", "GH_TOKEN", "GITHUB_TOKEN", "COPILOT_MODEL", "COPILOT_MODEL_FRONTIER",
                "COPILOT_MODEL_STANDARD", "COPILOT_MODEL_CHEAP"],
    "cursor": ["CURSOR_API_KEY", "CURSOR_MODEL", "CURSOR_MODEL_FRONTIER", "CURSOR_MODEL_STANDARD", "CURSOR_MODEL_CHEAP"],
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


def scoped_env(names: list[str], tenant: str = "default") -> dict[str, str]:
    """Values for exactly these names. A tenant's own keys (Settings → Keys) come first; another company never sees
    them. Platform keys are used for a tenant only with SPECLOOM_TENANT_KEY_FALLBACK=1."""
    env: dict[str, str] = {}
    own: dict[str, str] = {}
    admin = [n for n in names if n.startswith("ADMIN_")]
    if admin:  # the admin identity (granted per task by a ledger Decision): ADMIN_X is exported as X
        from . import secrets_store

        for name in admin:
            value = (secrets_store.get(name, tenant) if tenant != "default" else None) or os.environ.get(name)
            if value:
                env[name.removeprefix("ADMIN_")] = value
        names = [n for n in names if not n.startswith("ADMIN_")]
    if tenant != "default":
        from . import secrets_store

        for name in names:
            for candidate in (f"DEPLOY_{name}", name):
                value = secrets_store.get(candidate, tenant)
                if value:
                    own[name] = value
                    break
        if os.environ.get("SPECLOOM_TENANT_KEY_FALLBACK") != "1":
            return {**own, **env}
    for name in names:
        value = own.get(name) or os.environ.get(f"DEPLOY_{name}") or os.environ.get(name)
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
class DockerAccess:
    """What a deploy step to 'This computer' needs to drive Docker — and nothing else ever gets."""

    env_names: list[str] = field(default_factory=list)
    env_values: dict[str, str] = field(default_factory=dict)
    mounts: list[Mount] = field(default_factory=list)
    groups: list[str] = field(default_factory=list)
    network: str | None = None


def docker_access() -> DockerAccess:
    """Deploy engine for the local target (enterprise.md §1).

    - `engine` (docker compose): the isolated sandbox engine; the step gets its TLS client certs and address.
    - `host` (pip install on your own machine): the machine's Docker socket, for that one step only.
    """
    mode = os.environ.get("SPECLOOM_DEPLOY_DOCKER", "engine" if os.environ.get("DOCKER_HOST", "").startswith("tcp")
                          else "host")
    if mode == "engine":
        cert = os.environ.get("DOCKER_CERT_PATH")
        # The step shares the engine's network: the engine is localhost (a name in its TLS certificate) and the
        # product's published ports answer on localhost too, exactly like on a developer's machine.
        return DockerAccess(
            env_names=["DOCKER_TLS_VERIFY"],
            env_values={"DOCKER_HOST": "tcp://localhost:2376", "DOCKER_CERT_PATH": "/certs/client"},
            mounts=[Mount(Path(cert), "/certs/client")] if cert else [], network="host")
    sock = Path(os.environ.get("SPECLOOM_DOCKER_SOCKET", "/var/run/docker.sock"))
    if not sock.exists():
        return DockerAccess()
    try:
        gid = str(sock.stat().st_gid)
    except OSError:
        gid = "0"
    return DockerAccess(mounts=[Mount(sock, "/var/run/docker.sock", read_only=False)], groups=[gid])


@dataclass
class Sandbox:
    mode: str = field(default_factory=lambda: os.environ.get("SPECLOOM_SANDBOX", "local"))
    image: str = field(default_factory=lambda: os.environ.get("SPECLOOM_SANDBOX_IMAGE", "specloom-sandbox:latest"))
    network: str = field(default_factory=lambda: os.environ.get("SPECLOOM_SANDBOX_NETWORK", "bridge"))
    memory: str = field(default_factory=lambda: os.environ.get("SPECLOOM_SANDBOX_MEMORY", "4g"))
    cpus: str = field(default_factory=lambda: os.environ.get("SPECLOOM_SANDBOX_CPUS", "2"))
    # e.g. runsc (gVisor) or kata: a user-space kernel between the agent and the engine
    runtime: str = field(default_factory=lambda: os.environ.get("SPECLOOM_SANDBOX_RUNTIME", ""))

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
                    name: str, groups: list[str] | None = None, network: str | None = None,
                    plain_env: dict[str, str] | None = None) -> list[str]:
        args = [
            "docker", "run", "--rm", "--name", name, "--init",
            "--user", "10001:10001", "--cap-drop", "ALL", "--security-opt", "no-new-privileges",
            "--read-only", "--tmpfs", "/tmp:rw,exec,size=2g",  # nosec B108 - private tmpfs inside the container
            "--tmpfs", "/home/sandbox:rw,exec,size=2g",
            "--pids-limit", "1024", "--memory", self.memory, "--cpus", self.cpus,
            "--network", network or self.network,
            "-e", "HOME=/home/sandbox", "-w", "/work",
            "-v", f"{self.host_path(workdir)}:/work:rw",
        ]
        if (network or self.network) != "host":  # docker refuses host mappings in host network mode
            args += ["--add-host", "host.docker.internal:host-gateway"]
        if self.runtime:
            args += ["--runtime", self.runtime]
        for gid in groups or []:
            args += ["--group-add", gid]
        for m in mounts:
            args += ["-v", f"{self.host_path(m.host)}:{m.target}:{'ro' if m.read_only else 'rw'}"]
        for key in sorted(env):
            args += ["-e", key]  # value is taken from the docker client's environment, never put on argv
        for key, value in sorted((plain_env or {}).items()):  # non-secret settings only (engine address, cert path)
            args += ["-e", f"{key}={value}"]
        return args + [self.image, *argv]

    # ---------------------------------------------------------------- run

    async def run(
        self, argv: list[str] | str, workdir: Path, env_names: list[str] | None = None,
        mounts: list[Mount] | None = None, timeout: int = 1800, on_line: OnLine | None = None,
        label: str = "task", docker: DockerAccess | None = None, tenant: str = "default",
    ) -> tuple[int, str]:
        """Run a command (list, or a shell string) with only `env_names` exposed. Returns (exit code, output)."""
        mounts = list(mounts or [])
        secret_env = scoped_env(env_names or [], tenant)
        groups: list[str] = []
        network = None
        if docker is not None:  # only deploy steps to 'This computer'
            secret_env.update(scoped_env(docker.env_names, tenant))
            mounts += docker.mounts
            groups = docker.groups
            network = docker.network
        if self.mode == "docker":
            await ensure_image(self.image)
        command = ["sh", "-lc", argv] if isinstance(argv, str) else list(argv)
        base = {k: os.environ[k] for k in BASE_ENV if k in os.environ}
        if self.mode == "docker":
            name = f"specloom-{re.sub(r'[^a-z0-9-]', '-', label.lower())[:40]}-{uuid.uuid4().hex[:6]}"
            full = self.docker_argv(command, workdir, secret_env, mounts, name, groups, network,
                                    docker.env_values if docker else None)
            proc_env = {**base, **secret_env}
            for key in ("DOCKER_HOST", "DOCKER_CONFIG", "DOCKER_CERT_PATH", "DOCKER_TLS_VERIFY"):
                if key in os.environ:
                    proc_env[key] = os.environ[key]
            cwd = None
        else:
            name = None
            full = command
            proc_env = {**base, **secret_env, "HOME": os.environ.get("SPECLOOM_SANDBOX_HOME", os.environ.get("HOME", "/tmp"))}  # nosec B108
            if docker is not None:  # local mode: the deploy step uses this machine's Docker directly
                proc_env.update({k: v for k, v in os.environ.items() if k.startswith("DOCKER_")})
            cwd = str(workdir)
        proc = await asyncio.create_subprocess_exec(
            *full, cwd=cwd, env=proc_env, stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.STDOUT,
        )
        lines: list[str] = []

        async def emit_line(raw: bytes) -> None:
            line = raw.decode("utf-8", errors="replace").rstrip()
            lines.append(line[:MAX_KEPT_LINE] + (" …[truncated]" if len(line) > MAX_KEPT_LINE else ""))
            if len(lines) > 4000:
                del lines[:1000]
            if on_line and line:
                await on_line(line)

        async def pump() -> None:
            """Read in chunks and split on newlines ourselves: agents print single JSON lines of several MB (a whole
            file in one tool call), which StreamReader's line API rejects ("Separator is not found, and chunk
            exceed the limit")."""
            if proc.stdout is None:  # explicit: asserts vanish under python -O
                raise RuntimeError("internal invariant failed: proc.stdout is not None")
            buf = bytearray()
            while chunk := await proc.stdout.read(READ_CHUNK):
                buf += chunk
                while (nl := buf.find(b"\n")) >= 0:
                    await emit_line(bytes(buf[:nl]))
                    del buf[:nl + 1]
                if len(buf) > MAX_LINE:  # a runaway line with no newline: hand it over and keep going
                    await emit_line(bytes(buf))
                    buf.clear()
            if buf:
                await emit_line(bytes(buf))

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


READ_CHUNK = 1 << 16           # 64 KiB reads
MAX_LINE = 64 * 1024 * 1024    # a single output line may be this large before it is handed over unsplit
MAX_KEPT_LINE = 20_000         # what is kept of one line for the task's log/summary


async def _docker_kill(name: str) -> None:
    proc = await asyncio.create_subprocess_exec("docker", "rm", "-f", name, stdout=asyncio.subprocess.DEVNULL,
                                                stderr=asyncio.subprocess.DEVNULL)
    await proc.wait()


_image_lock: asyncio.Lock | None = None
_image_ready: set[str] = set()
image_status: dict[str, str] = {}


async def _docker(*args: str, timeout: int = 3600) -> tuple[int, str]:
    env = {k: v for k, v in os.environ.items() if k in BASE_ENV or k.startswith("DOCKER_")}
    proc = await asyncio.create_subprocess_exec("docker", *args, env=env, stdout=asyncio.subprocess.PIPE,
                                                stderr=asyncio.subprocess.STDOUT)
    try:
        out, _ = await asyncio.wait_for(proc.communicate(), timeout=timeout)
    except TimeoutError:
        proc.kill()
        return 124, "timed out"
    return proc.returncode or 0, out.decode("utf-8", errors="replace")


async def ensure_image(image: str) -> bool:
    """Make sure the sandbox image exists in the engine: pull a published one, or build it from the bundled context.

    The isolated engine starts empty, so the first task (or the worker at start-up) prepares it once.
    """
    global _image_lock
    if image in _image_ready:
        return True
    if _image_lock is None:
        _image_lock = asyncio.Lock()
    async with _image_lock:
        if image in _image_ready:
            return True
        code, _ = await _docker("image", "inspect", image, timeout=60)
        if code != 0:
            pull = os.environ.get("SPECLOOM_SANDBOX_IMAGE_PULL")  # e.g. ghcr.io/<owner>/spec-loom-sandbox:0.6.0
            context = os.environ.get("SPECLOOM_SANDBOX_CONTEXT")
            if pull:
                image_status[image] = f"pulling {pull}"
                code, out = await _docker("pull", pull)
                if code == 0:
                    code, out = await _docker("tag", pull, image, timeout=60)
            elif context and Path(context, "Dockerfile").is_file():
                image_status[image] = "building (first start only, a few minutes)"
                args = ["build", "-t", image]
                for flag in ("INSTALL_AZURE_CLI", "INSTALL_AWS_CLI", "INSTALL_GCLOUD"):
                    if os.environ.get(flag, "").lower() == "true":
                        args += ["--build-arg", f"{flag}=true"]
                code, out = await _docker(*args, context)
            else:
                out = "no SPECLOOM_SANDBOX_IMAGE_PULL or SPECLOOM_SANDBOX_CONTEXT to prepare it from"
            if code != 0:
                image_status[image] = f"failed: {out[-400:]}"
                return False
        _image_ready.add(image)
        image_status[image] = "ready"
        return True


def get_sandbox() -> Sandbox:
    return Sandbox()
