"""Product workspaces. Every product is its own Git repo, outside the SpecLoom source tree (Article VIII)."""

from __future__ import annotations

import asyncio
import os
import shutil
import subprocess
from pathlib import Path

from .config import get_settings

_GIT_ENV = {
    "GIT_AUTHOR_NAME": os.environ.get("SPECLOOM_GIT_NAME", "SpecLoom"),
    "GIT_AUTHOR_EMAIL": os.environ.get("SPECLOOM_GIT_EMAIL", "specloom@localhost"),
    "GIT_COMMITTER_NAME": os.environ.get("SPECLOOM_GIT_NAME", "SpecLoom"),
    "GIT_COMMITTER_EMAIL": os.environ.get("SPECLOOM_GIT_EMAIL", "specloom@localhost"),
    "GIT_TERMINAL_PROMPT": "0",
}

_commit_lock = asyncio.Lock()

PRODUCT_GITIGNORE = """node_modules/
.venv/
__pycache__/
.env
dist/
build/
.next/
coverage/
*.log
"""


class WorkspaceError(ValueError):
    pass


def workspace_root() -> Path:
    root = get_settings().workspace_root
    root.mkdir(parents=True, exist_ok=True)
    return root


def assert_isolated(path: Path) -> Path:
    """Refuse any product path inside the SpecLoom source tree."""
    resolved = path.resolve()
    framework = get_settings().framework_root.resolve()
    if resolved == framework or framework in resolved.parents:
        raise WorkspaceError(
            f"Product folder {resolved} is inside the SpecLoom source tree ({framework}). "
            "Set SPECLOOM_WORKSPACE to a folder outside the framework."
        )
    return resolved


def git(cwd: Path, *args: str, check: bool = True, timeout: int = 300) -> subprocess.CompletedProcess[str]:
    env = {**os.environ, **_GIT_ENV}
    result = subprocess.run(["git", *args], cwd=cwd, env=env, capture_output=True, text=True, timeout=timeout)
    if check and result.returncode != 0:
        raise WorkspaceError(f"git {' '.join(args)} failed: {result.stderr.strip() or result.stdout.strip()}")
    return result


def unique_dir(base: str) -> Path:
    root = workspace_root()
    candidate = root / base
    i = 2
    while candidate.exists():
        candidate = root / f"{base}-{i}"
        i += 1
    return assert_isolated(candidate)


def init_product(path: Path, name: str, description: str) -> None:
    assert_isolated(path)
    path.mkdir(parents=True, exist_ok=False)
    (path / "docs" / "spec").mkdir(parents=True)
    (path / ".gitignore").write_text(PRODUCT_GITIGNORE, encoding="utf-8")
    (path / "README.md").write_text(f"# {name}\n\n{description.strip()}\n", encoding="utf-8")
    (path / "docs" / "spec" / "VERSION").write_text("0.0.0\n", encoding="utf-8")
    git(path, "init", "-b", "main")
    git(path, "add", "-A")
    git(path, "commit", "-m", "chore: initialize product repository")


def clone(url: str, dest: Path) -> None:
    assert_isolated(dest)
    dest.parent.mkdir(parents=True, exist_ok=True)
    result = subprocess.run(
        ["git", "clone", "--depth", "50", url, str(dest)],
        capture_output=True, text=True, timeout=900, env={**os.environ, **_GIT_ENV},
    )
    if result.returncode != 0:
        raise WorkspaceError(f"Could not clone {url}: {result.stderr.strip()}")


def resolve_target(target: str) -> Path:
    """Door B: a product folder name in the workspace, or a Git URL cloned into the workspace."""
    if target.startswith(("https://", "git@")):
        name = target.rstrip("/").split("/")[-1].removesuffix(".git") or "product"
        dest = unique_dir(name)
        clone(target, dest)
        return dest
    path = assert_isolated(workspace_root() / target)
    if not (path / ".git").exists():
        raise WorkspaceError(f"{target} is not a Git product in the workspace")
    return path


def resolve_source(source_path: str | None, git_url: str | None, slug: str) -> Path:
    """Door C: the existing app, read-only. Local folders must live under SPECLOOM_SOURCES."""
    if git_url:
        dest = workspace_root() / ".sources" / slug
        if dest.exists():
            shutil.rmtree(dest)
        clone(git_url, dest)
        return dest
    settings = get_settings()
    if settings.sources_root is None:
        raise WorkspaceError("Local folders need SPECLOOM_SOURCES set (see .env.example)")
    path = (settings.sources_root / (source_path or "")).resolve()
    if settings.sources_root not in path.parents and path != settings.sources_root:
        raise WorkspaceError("Source folder must be inside the sources root")
    if not path.is_dir():
        raise WorkspaceError(f"Source folder not found: {source_path}")
    return path


def create_branch(path: Path, branch: str) -> None:
    current = git(path, "rev-parse", "--abbrev-ref", "HEAD").stdout.strip()
    if current != "main":
        git(path, "checkout", "main", check=False)
    git(path, "checkout", "-B", branch)


async def commit_paths(path: Path, globs: list[str], message: str) -> bool:
    """Commit only the files a task owns. Serialized because tasks share one working copy in v0.1."""
    async with _commit_lock:
        return await asyncio.to_thread(_commit_sync, path, globs, message)


def _commit_sync(path: Path, globs: list[str], message: str) -> bool:
    specs = [f":(glob){g}" for g in globs] if globs else ["."]
    git(path, "add", "-A", "--", *specs, check=False)
    staged = git(path, "diff", "--cached", "--quiet", check=False)
    if staged.returncode == 0:
        return False
    git(path, "commit", "-m", message)
    return True


def list_products() -> list[dict[str, str]]:
    root = workspace_root()
    items = []
    for child in sorted(root.iterdir()):
        if child.is_dir() and not child.name.startswith(".") and (child / ".git").exists():
            version_file = child / "docs" / "spec" / "VERSION"
            version = version_file.read_text(encoding="utf-8").strip() if version_file.exists() else "unknown"
            items.append({"name": child.name, "version": version})
    return items


def list_sources() -> list[str]:
    root = get_settings().sources_root
    if root is None or not root.exists():
        return []
    return sorted(c.name for c in root.iterdir() if c.is_dir() and not c.name.startswith("."))


def list_spec_files(path: Path) -> list[str]:
    spec = path / "docs" / "spec"
    if not spec.exists():
        return []
    return sorted(str(p.relative_to(path)) for p in spec.rglob("*") if p.is_file())


def read_product_file(path: Path, rel: str, limit: int = 200_000) -> str:
    target = (path / rel).resolve()
    if path.resolve() not in target.parents:
        raise WorkspaceError("Path escapes the product folder")
    if not target.is_file():
        raise WorkspaceError("File not found")
    return target.read_text(encoding="utf-8", errors="replace")[:limit]
