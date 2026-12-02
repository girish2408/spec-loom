"""`specloom` — install SpecLoom on a machine and run it (pip install spec-loom).

    specloom init      create ~/.specloom (config, editable packs, admin token) and build the sandbox image
    specloom start     run the portal + API + worker on http://localhost:8000 and open the browser
    specloom worker    run an extra worker (needs a shared PostgreSQL DATABASE_URL)
    specloom doctor    check Docker, git, sandbox image, model keys and ports
    specloom signin    print the sign-in link again
    specloom sandbox build   (re)build the locked-down sandbox image the agents run in
    specloom scan [folder]   run the guardrail pack's code analysis (SAST, SCA, secrets, IaC, SBOM) on a folder
    specloom migrate         create or upgrade the database schema (before starting a new version)
"""

from __future__ import annotations

import argparse
import os
import secrets
import shutil
import socket
import subprocess
import sys
import webbrowser
from pathlib import Path

from . import __version__
from .config import BUNDLE_DIR, _repo_root, home_dir

SANDBOX_IMAGE = "specloom-sandbox:latest"
CONFIG = "config.env"


# ---------------------------------------------------------------------------- config file


def read_config(home: Path) -> dict[str, str]:
    path = home / CONFIG
    values: dict[str, str] = {}
    if path.is_file():
        for line in path.read_text("utf-8").splitlines():
            line = line.strip()
            if line and not line.startswith("#") and "=" in line:
                key, _, value = line.partition("=")
                values[key.strip()] = value.strip().strip('"')
    return values


def write_config(home: Path, values: dict[str, str]) -> None:
    lines = ["# SpecLoom configuration (created by `specloom init`). Keys you add in the portal are stored",
             "# encrypted in the database, not here.", ""]
    lines += [f"{k}={v}" for k, v in values.items()]
    path = home / CONFIG
    path.write_text("\n".join(lines) + "\n", encoding="utf-8")
    path.chmod(0o600)


def apply_config(home: Path) -> dict[str, str]:
    """Environment for the server: config.env, overridden by anything already set in the shell."""
    values = read_config(home)
    for key, value in values.items():
        os.environ.setdefault(key, value)
    os.environ.setdefault("SPECLOOM_HOME", str(home))
    return values


# ---------------------------------------------------------------------------- checks


def docker_ok() -> bool:
    if not shutil.which("docker"):
        return False
    try:
        return subprocess.run(["docker", "info"], capture_output=True, timeout=20).returncode == 0
    except (OSError, subprocess.TimeoutExpired):
        return False


def image_present(image: str = SANDBOX_IMAGE) -> bool:
    try:
        return subprocess.run(["docker", "image", "inspect", image], capture_output=True, timeout=20).returncode == 0
    except (OSError, subprocess.TimeoutExpired):
        return False


def port_free(host: str, port: int) -> bool:
    with socket.socket() as sock:
        sock.settimeout(0.5)
        return sock.connect_ex((host, port)) != 0


def sandbox_context() -> Path | None:
    for candidate in (BUNDLE_DIR / "sandbox", (_repo_root() or Path("/nonexistent")) / "apps" / "sandbox"):
        if (candidate / "Dockerfile").is_file():
            return candidate
    return None


# ---------------------------------------------------------------------------- commands


def cmd_init(args: argparse.Namespace) -> int:
    home = Path(args.home).expanduser().resolve() if args.home else home_dir()
    home.mkdir(parents=True, exist_ok=True)
    values = read_config(home)
    workspace = Path(args.workspace or values.get("SPECLOOM_WORKSPACE") or Path.home() / "SpecLoomProjects").expanduser()
    workspace.mkdir(parents=True, exist_ok=True)
    values.setdefault("SPECLOOM_AUTH", "token")
    values.setdefault("SPECLOOM_BOOTSTRAP_ADMIN_TOKEN", "slt_" + secrets.token_urlsafe(32))
    values.setdefault("SPECLOOM_SECRET_KEY", secrets.token_urlsafe(32))
    values["SPECLOOM_WORKSPACE"] = str(workspace)
    values.setdefault("DATABASE_URL", f"sqlite:///{home / 'specloom.db'}")
    values.setdefault("SPECLOOM_SANDBOX", "docker" if docker_ok() else "local")
    write_config(home, values)

    packs = home / "packs"
    bundled = BUNDLE_DIR / "packs" if (BUNDLE_DIR / "packs").is_dir() else (_repo_root() or Path()) / "packs"
    if not packs.exists() and bundled.is_dir():
        shutil.copytree(bundled, packs)
        print(f"✓ Company packs copied to {packs} — edit them to match how your company works")
    print(f"✓ SpecLoom home: {home}")
    print(f"✓ Products will be created in: {workspace}")

    if values["SPECLOOM_SANDBOX"] == "docker" and not args.no_sandbox and not image_present():
        print("… Building the sandbox image the agents run in (first time only, a few minutes)")
        cmd_sandbox_build(args)
    elif values["SPECLOOM_SANDBOX"] != "docker":
        print("! Docker not found: agents will run as local processes (fine for a demo, not isolated).")
        print("  Install Docker Desktop, then run `specloom init` again for isolated sandboxes.")
    print("\nNext: `specloom start` — then add your model key in Settings → Keys.")
    return 0


def cmd_sandbox_build(args: argparse.Namespace) -> int:
    context = sandbox_context()
    if context is None:
        print("Sandbox Dockerfile not found in this installation.", file=sys.stderr)
        return 1
    build = ["docker", "build", "-t", SANDBOX_IMAGE, str(context)]
    for flag in getattr(args, "with_cli", None) or []:
        build[2:2] = ["--build-arg", f"INSTALL_{flag.upper()}_CLI=true" if flag != "gcloud" else "INSTALL_GCLOUD=true"]
    return subprocess.call(build)  # noqa: S603


LOCAL_SIGNIN = "Local sign-in (specloom signin)"


def signin_url(host: str, port: int, home: Path) -> str:
    """A link that signs this computer's owner in. The setup token works once; after that a fresh personal admin
    token is created here (whoever can run this command already owns ~/.specloom: its database and keys)."""
    shown = "localhost" if host in ("127.0.0.1", "0.0.0.0") else host  # noqa: S104  # nosec B104 - comparison, not a bind
    token = read_config(home).get("SPECLOOM_BOOTSTRAP_ADMIN_TOKEN", "")
    try:
        token = local_admin_token(home) or token
    except Exception as exc:  # noqa: BLE001 - a link is still useful when the database is not ready yet
        print(f"(could not create a personal sign-in token: {exc})", file=sys.stderr)
    return f"http://{shown}:{port}/signin#token={token}" if token else f"http://{shown}:{port}/"


def local_admin_token(home: Path, subject: str = "admin") -> str | None:
    """None while the single-use setup token is still unused; otherwise a new admin token (older local sign-in
    tokens for the same person are revoked, so only the newest link works)."""
    from datetime import UTC, datetime

    from sqlalchemy import select

    from . import audit
    from .auth import bootstrap_consumed, hash_token, new_token
    from .db import init_engine, session_scope
    from .models import ApiToken

    apply_config(home)
    init_engine()
    if not bootstrap_consumed():
        return None
    token = new_token()
    with session_scope() as s:
        for old in s.scalars(select(ApiToken).where(ApiToken.name == LOCAL_SIGNIN, ApiToken.subject == subject,
                                                     ApiToken.revoked_at.is_(None))):
            old.revoked_at = datetime.now(UTC)
        s.add(ApiToken(name=LOCAL_SIGNIN, subject=subject, roles=["admin"], tenant="default",
                       token_hash=hash_token(token), created_by="specloom-cli"))
    audit.record("specloom-cli", "token.local_signin", f"subject:{subject}", {})
    return token


def cmd_start(args: argparse.Namespace) -> int:
    home = home_dir()
    if not (home / CONFIG).is_file():
        print("First run: setting up SpecLoom …")
        cmd_init(argparse.Namespace(home=None, workspace=None, no_sandbox=args.no_sandbox))
    apply_config(home)
    if not port_free(args.host, args.port):
        print(f"Port {args.port} is already in use. Stop the other process or use --port.", file=sys.stderr)
        return 1
    os.environ.setdefault("SPECLOOM_EMBEDDED_WORKER", "0" if args.no_worker else "1")
    os.environ.setdefault("SPECLOOM_CORS_ORIGINS", f"http://localhost:{args.port},http://127.0.0.1:{args.port}")
    os.environ.setdefault("SPECLOOM_PORTAL_URL", f"http://localhost:{args.port}")
    if (ctx := sandbox_context()) is not None:
        os.environ.setdefault("SPECLOOM_SANDBOX_CONTEXT", str(ctx))  # the worker builds the image if it is missing
    if os.environ.get("SPECLOOM_SANDBOX") == "docker" and not image_present():
        print("! Sandbox image missing: the worker builds it before the first task (or run `specloom sandbox build`).")
    url = signin_url(args.host, args.port, home)
    print(f"\nSpecLoom {__version__} is starting at http://localhost:{args.port}")
    print(f"Sign in: {url}\n(Keep this link private: it signs you in as admin. `specloom signin` prints it again.)\n")
    if not args.no_browser:
        try:
            webbrowser.open(url)
        except Exception:  # noqa: BLE001,S110  # nosec B110 - no browser on this machine is fine
            pass
    import uvicorn

    uvicorn.run("specloom.main:app", host=args.host, port=args.port, log_level=args.log_level)
    return 0


def cmd_worker(_: argparse.Namespace) -> int:
    apply_config(home_dir())
    from .worker import main as worker_main

    worker_main()
    return 0


def cmd_signin(args: argparse.Namespace) -> int:
    print(signin_url("localhost", args.port, home_dir()))
    return 0


def cmd_doctor(args: argparse.Namespace) -> int:
    home = home_dir()
    values = apply_config(home)
    checks: list[tuple[str, bool, str]] = []
    checks.append(("Python ≥ 3.11", sys.version_info >= (3, 11), sys.version.split()[0]))
    checks.append(("git", bool(shutil.which("git")), shutil.which("git") or "install git"))
    has_docker = docker_ok()
    checks.append(("Docker running", has_docker, "isolated sandboxes" if has_docker else "agents would run unisolated"))
    if has_docker:
        checks.append(("Sandbox image", image_present(), "run `specloom sandbox build`" if not image_present() else SANDBOX_IMAGE))
    checks.append(("Initialised", (home / CONFIG).is_file(), str(home)))
    checks.append(("Portal bundled", (BUNDLE_DIR / "portal" / "index.html").is_file() or bool(_repo_root()),
                   "web UI included" if (BUNDLE_DIR / "portal").is_dir() else "source checkout: run apps/web"))
    checks.append((f"Port {args.port} free", port_free("127.0.0.1", args.port), "or SpecLoom is already running"))
    try:
        from . import secrets_store
        from .db import init_engine

        init_engine()
        stored = secrets_store.names()
    except Exception:  # noqa: BLE001 - doctor must not crash
        stored = []
    from . import signin

    for k in stored:  # keys sealed in Settings → Keys count as set
        os.environ.setdefault(k, "(sealed)")
    agents = []
    for st in signin.overview():
        if st["harness"] == "generic":
            continue
        active = next((m for m in st["methods"] if m["ready"]), None)
        agents.append((st["harness"], active))
    key = any(a for _, a in agents)
    checks.append(("An agent signed in", key, ", ".join(f"{h}: {a['label']}" for h, a in agents if a)
                   or "none yet — see the options below"))
    width = max(len(c[0]) for c in checks)
    for name, ok, note in checks:
        print(f"{'✓' if ok else '✗'} {name.ljust(width)}  {note}")
    print("\nSign-in options per coding agent (any one is enough):")
    for st in signin.overview():
        print(f"  {st['harness']}")
        for m in st["methods"]:
            print(f"    {'✓' if m['ready'] else '·'} {m['label']}: {m['note'] if m['ready'] else m['how']}")
    _ = values
    return 0 if all(ok for name, ok, _ in checks if name not in (f"Port {args.port} free", "An agent signed in")) else 1


def cmd_stack(args: argparse.Namespace) -> int:
    from . import stackspec
    from .packs import list_stacks

    if args.action == "draft":
        result = stackspec.draft(args.describe, Path(args.repo).resolve() if args.repo else None, args.id)
        if args.out:
            Path(args.out).write_text(result["yaml"], encoding="utf-8")
            print(f"Draft written to {args.out}")
        else:
            print(result["yaml"])
        print("\nStill to fill in before it is supported:" if result["problems"] else "\nThe draft validates.")
        for problem in result["problems"]:
            print(f"  - {problem}")
        return 0
    rows = stackspec.matrix(list_stacks())
    if args.action == "matrix":
        print(stackspec.matrix_markdown(rows))
        return 0
    bad = [r for r in rows if not r["supported"]]
    for r in rows:
        print(f"{'OK ' if r['supported'] else 'BAD'} {r['id']:<22} {r['tier']:<12} " + "; ".join(r["problems"]))
    return 1 if bad else 0


def cmd_practices(args: argparse.Namespace) -> int:
    import asyncio

    from . import practices
    from .packs import get_stack

    folder = Path(args.folder).resolve()
    stack = get_stack(args.stack)
    layers = [x for x in args.layers.split(",") if x] or [k for k in (stack.get("toolchain") or {})]
    scope = practices.Scope(layers=set(layers), languages={str(t.get("language")) for t in
                                                            (stack.get("toolchain") or {}).values()},
                            options=set(args.option), stack=stack["id"])

    async def run(cmd: str) -> tuple[int, str]:
        proc = await asyncio.create_subprocess_shell(  # nosec B604 - commands come from the practice packs
            cmd, cwd=folder, stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.STDOUT)
        out, _ = await asyncio.wait_for(proc.communicate(), 900)
        return proc.returncode or 0, out.decode(errors="replace")

    report = asyncio.run(practices.evaluate(folder, scope, run=run if args.run else None))
    print(practices.report_markdown(report))
    return 1 if report["required_failed"] else 0


def cmd_scan(args: argparse.Namespace) -> int:
    """The security gate's toolchain on any folder, with the tools installed on this machine (or in the sandbox)."""
    import asyncio

    from . import analysis
    from .packs import get_guardrails

    folder = Path(args.folder).resolve()
    pack = get_guardrails(args.pack)
    toolchain = (pack.get("security") or {}).get("toolchain") or {}
    if args.only:
        toolchain = analysis.select_tools(toolchain, set(args.only))

    async def sh(cmd: str, cwd: Path, timeout: int = 1800, env_names: list[str] | None = None,
                 label: str = "") -> tuple[int, str]:
        proc = await asyncio.create_subprocess_shell(  # nosec B604 - commands come from the guardrail pack
            cmd, cwd=cwd, stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.STDOUT)
        out, _ = await asyncio.wait_for(proc.communicate(), timeout)
        return proc.returncode or 0, out.decode(errors="replace")

    async def emit(level: str, message: str) -> None:
        print(message, file=sys.stderr)

    results = asyncio.run(analysis.run_static(folder, toolchain, sh, emit, docker_sandbox=False, simulated=False))
    report = folder / analysis.SEC_DIR / "code-analysis.md"
    report.write_text(analysis.report_markdown(results, list((pack.get("security") or {}).get("standards", []))),
                      encoding="utf-8")
    ok, summary = analysis.summarise(results)
    print(summary)
    print(f"Report: {report}")
    return 0 if ok else 1


def cmd_migrate(args: argparse.Namespace) -> int:
    """Create or upgrade the database schema (run before starting a new version; the Helm chart runs it as a hook)."""
    from .db import init_engine

    init_engine()
    print("Database schema is up to date")
    return 0


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="specloom", description="SpecLoom — spec-driven autonomous SDLC")
    parser.add_argument("--version", action="version", version=f"specloom {__version__}")
    sub = parser.add_subparsers(dest="command")

    p = sub.add_parser("init", help="set up ~/.specloom and the sandbox image")
    p.add_argument("--home")
    p.add_argument("--workspace", help="where products are created (default ~/SpecLoomProjects)")
    p.add_argument("--no-sandbox", action="store_true", help="skip building the sandbox image")
    p.set_defaults(func=cmd_init)

    p = sub.add_parser("start", help="run SpecLoom (portal + API + worker)")
    p.add_argument("--host", default="127.0.0.1")
    p.add_argument("--port", type=int, default=8000)
    p.add_argument("--no-browser", action="store_true")
    p.add_argument("--no-worker", action="store_true", help="API + portal only; run `specloom worker` separately")
    p.add_argument("--no-sandbox", action="store_true")
    p.add_argument("--log-level", default="info")
    p.set_defaults(func=cmd_start)

    sub.add_parser("worker", help="run a worker process").set_defaults(func=cmd_worker)

    p = sub.add_parser("doctor", help="check this machine")
    p.add_argument("--port", type=int, default=8000)
    p.set_defaults(func=cmd_doctor)

    p = sub.add_parser("signin", help="print the admin sign-in link")
    p.add_argument("--port", type=int, default=8000)
    p.set_defaults(func=cmd_signin)

    p = sub.add_parser("sandbox", help="manage the sandbox image")
    p.add_argument("action", choices=["build"])
    p.add_argument("--with-cli", action="append", choices=["azure", "aws", "gcloud"], help="add a cloud CLI")
    p.set_defaults(func=cmd_sandbox_build)

    p = sub.add_parser("migrate", help="create or upgrade the database schema")
    p.set_defaults(func=cmd_migrate)

    p = sub.add_parser("scan", help="run the pack's code analysis on a folder")
    p.add_argument("folder", nargs="?", default=".")
    p.add_argument("--pack", default="default-secure", help="guardrail pack whose toolchain and thresholds to use")
    p.add_argument("--only", action="append", help="run only these tools (repeatable), e.g. --only osv-scanner")
    p.set_defaults(func=cmd_scan)

    p = sub.add_parser("stack", help="validate stack packs, print the support matrix, or draft a new stack")
    p.add_argument("action", choices=["validate", "matrix", "draft"])
    p.add_argument("--id", default="custom", help="id for a drafted stack")
    p.add_argument("--describe", default="", help="describe the stack, e.g. 'Go chi API with a React SPA'")
    p.add_argument("--repo", help="draft from an existing repository folder")
    p.add_argument("--out", help="write the draft YAML here")
    p.set_defaults(func=cmd_stack)

    p = sub.add_parser("practices", help="check a folder against the practice packs")
    p.add_argument("folder", nargs="?", default=".")
    p.add_argument("--stack", default="standard")
    p.add_argument("--layers", default="", help="comma-separated layers (default: the stack's code layers)")
    p.add_argument("--option", action="append", default=[], help="practice option, e.g. public (repeatable)")
    p.add_argument("--run", action="store_true", help="also run command checks on this machine")
    p.set_defaults(func=cmd_practices)

    args = parser.parse_args(argv)
    if not getattr(args, "func", None):
        parser.print_help()
        return 0
    return int(args.func(args) or 0)


if __name__ == "__main__":  # pragma: no cover
    raise SystemExit(main())
