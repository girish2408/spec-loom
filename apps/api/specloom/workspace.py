"""Product workspaces. Every product is its own Git repo, outside the SpecLoom source tree (Article VIII)."""

from __future__ import annotations

import asyncio
import os
import shutil
import subprocess
import weakref
from pathlib import Path

from .config import get_settings

_GIT_ENV = {
    "GIT_AUTHOR_NAME": os.environ.get("SPECLOOM_GIT_NAME", "SpecLoom"),
    "GIT_AUTHOR_EMAIL": os.environ.get("SPECLOOM_GIT_EMAIL", "specloom@localhost"),
    "GIT_COMMITTER_NAME": os.environ.get("SPECLOOM_GIT_NAME", "SpecLoom"),
    "GIT_COMMITTER_EMAIL": os.environ.get("SPECLOOM_GIT_EMAIL", "specloom@localhost"),
    "GIT_TERMINAL_PROMPT": "0",
}

_commit_locks: weakref.WeakKeyDictionary[asyncio.AbstractEventLoop, asyncio.Lock] = weakref.WeakKeyDictionary()


def _commit_lock() -> asyncio.Lock:
    """One commit/merge lock per event loop (the worker has one; tests create several)."""
    loop = asyncio.get_running_loop()
    lock = _commit_locks.get(loop)
    if lock is None:
        lock = _commit_locks[loop] = asyncio.Lock()
    return lock

PRODUCT_GITIGNORE = """node_modules/
.venv/
__pycache__/
.env
.env.*
!.env.example
dist/
build/
.next/
coverage/
*.log
# infrastructure state and variables can contain secrets — keep them in the remote state backend
*.tfstate
*.tfstate.*
.terraform/
*.tfvars
!*.tfvars.example
crash.log
"""

FORBIDDEN_TRACKED = ["*.tfstate", "*.tfstate.*", ".terraform/*", "*.tfvars", ".env", ".env.*"]


class WorkspaceError(ValueError):
    pass


def workspace_root() -> Path:
    """This tenant's product folder (tenancy.py); the shared root for single-company installs."""
    from .tenancy import scoped_root

    root = scoped_root(get_settings().workspace_root)
    root.mkdir(parents=True, exist_ok=True)
    return root


def sources_root() -> Path | None:
    from .tenancy import scoped_root

    root = get_settings().sources_root
    return scoped_root(root) if root is not None else None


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
    root = sources_root()
    if root is None:
        raise WorkspaceError("Local folders need SPECLOOM_SOURCES set (see .env.example)")
    root = root.resolve()
    path = (root / (source_path or "")).resolve()
    if root not in path.parents and path != root:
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
    async with _commit_lock():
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
    root = sources_root()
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


# ---------------------------------------------------------------- worktree per task (enterprise.md §3)


def _safe(key: str) -> str:
    return "".join(c if c.isalnum() or c in "-_" else "-" for c in key)[:60]


def create_worktree(product_dir: Path, key: str, base_ref: str) -> tuple[Path, str]:
    """A private working copy for one task, branched from `base_ref` (usually main, or the change branch)."""
    root = workspace_root() / ".worktrees" / product_dir.name
    root.mkdir(parents=True, exist_ok=True)
    branch = f"task/{_safe(key)}"
    path = root / f"{_safe(key)}-{os.getpid()}-{len(list(root.iterdir()))}"
    git(product_dir, "worktree", "prune", check=False)
    git(product_dir, "worktree", "add", "-B", branch, str(path), base_ref)
    return path, branch


def remove_worktree(product_dir: Path, path: Path, branch: str) -> None:
    git(product_dir, "worktree", "remove", "--force", str(path), check=False)
    if path.exists():
        shutil.rmtree(path, ignore_errors=True)
    git(product_dir, "branch", "-D", branch, check=False)


def _owned(rel: str, owns: list[str]) -> bool:
    import fnmatch

    return any(rel == p or fnmatch.fnmatch(rel, p) for p in owns)


def changed_files(path: Path) -> list[str]:
    out = git(path, "status", "--porcelain", "--untracked-files=all", check=False).stdout
    files = []
    for line in out.splitlines():
        rel = line[3:].strip().strip('"')
        files.append(rel.split(" -> ", 1)[1] if " -> " in rel else rel)
    return [f for f in files if f]


def commit_worktree(path: Path, owns: list[str], message: str) -> tuple[bool, list[str]]:
    """Commit only owned paths in the task's worktree; drop everything else. Returns (committed, dropped)."""
    changed = changed_files(path)
    dropped = [f for f in changed if not _owned(f, owns)]
    for rel in dropped:
        tracked = git(path, "ls-files", "--error-unmatch", "--", rel, check=False).returncode == 0
        if tracked:
            git(path, "checkout", "--", rel, check=False)
        else:
            target = (path / rel).resolve()
            if path.resolve() in target.parents and target.is_file():
                target.unlink()
    keep = [f for f in changed if f not in dropped]
    if not keep:
        return False, dropped
    git(path, "add", "-A", "--", *keep)
    git(path, "commit", "-m", message)
    return True, dropped


def merge_task_branch(product_dir: Path, branch: str, target: str) -> list[str]:
    """Merge a finished task branch into the run's branch. Returns conflicting files ([] on success)."""
    current = git(product_dir, "rev-parse", "--abbrev-ref", "HEAD").stdout.strip()
    if current != target:
        git(product_dir, "checkout", target)
    result = git(product_dir, "merge", "--no-ff", "--no-edit", "-m", f"merge {branch}", branch, check=False)
    if result.returncode == 0:
        return []
    conflicts = git(product_dir, "diff", "--name-only", "--diff-filter=U", check=False).stdout.split()
    git(product_dir, "merge", "--abort", check=False)
    return conflicts or ["(merge failed: " + (result.stderr or result.stdout).strip()[:300] + ")"]


async def finish_task(product_dir: Path, wt: Path, branch: str, target: str, owns: list[str],
                      message: str) -> tuple[bool, list[str], list[str]]:
    """Commit owned paths in the worktree and merge into `target` under the merge lock.

    Returns (merged_something, dropped_files, conflicts)."""
    async with _commit_lock():
        committed, dropped = await asyncio.to_thread(commit_worktree, wt, owns, message)
        if not committed:
            return False, dropped, []
        conflicts = await asyncio.to_thread(merge_task_branch, product_dir, branch, target)
        return not conflicts, dropped, conflicts


def tracked_forbidden(product_dir: Path) -> list[str]:
    import fnmatch

    files = git(product_dir, "ls-files", check=False).stdout.splitlines()
    return [f for f in files if any(fnmatch.fnmatch(f, p) or fnmatch.fnmatch(f.split("/")[-1], p)
                                    for p in FORBIDDEN_TRACKED) and not f.endswith(".example")]


def head(product_dir: Path, ref: str = "HEAD") -> str:
    return git(product_dir, "rev-parse", ref, check=False).stdout.strip()


def diff_stat(product_dir: Path, base: str | None, ref: str) -> list[dict[str, str]]:
    if not base:
        roots = git(product_dir, "rev-list", "--max-parents=0", ref, check=False).stdout.strip().splitlines()[:1]
        base = roots[0] if roots else ref
    out = git(product_dir, "diff", "--numstat", f"{base}..{ref}", check=False).stdout
    rows = []
    for line in out.splitlines():
        parts = line.split("\t")
        if len(parts) == 3:
            rows.append({"added": parts[0], "removed": parts[1], "file": parts[2]})
    return rows
