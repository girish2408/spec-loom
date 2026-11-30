"""Evidence: what each task read and wrote, by content hash (docs/specs/governance.md §Evidence).

When a task passes, SpecLoom records the sha256 of every file it produced (its `owns`) and every spec file it was told
to read (its playbook's `reads`), plus the commit. Later:

- **stale check**: if an input changed after the task finished (a CR edited the PRD after the architecture was
  written), the task is stale — its output may no longer match. Stale tasks are listed on the run and in the release
  approval evidence.
- **tamper check**: if an output changed outside a task (a hand edit), it shows up as an unexplained change.
"""

from __future__ import annotations

import fnmatch
import hashlib
from pathlib import Path
from typing import Any

from sqlalchemy import select

from .db import session_scope
from .models import Node

SKIP_DIRS = {".git", "node_modules", ".venv", "dist", "build", ".next", "__pycache__"}
MAX_FILES = 400


def sha256(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as fh:
        for chunk in iter(lambda: fh.read(65536), b""):
            h.update(chunk)
    return h.hexdigest()


def _files(product: Path, pattern: str) -> list[Path]:
    pattern = pattern.strip().rstrip("/")
    if not pattern or pattern.startswith(("the ", "every ")):
        return []
    direct = product / pattern
    if direct.is_file():
        return [direct]
    if direct.is_dir():
        pattern = pattern + "/**"
    if "*" not in pattern:
        return []
    root = product / pattern.split("*")[0].rsplit("/", 1)[0] if "/" in pattern.split("*")[0] else product
    out = []
    for path in root.rglob("*") if root.exists() else []:
        if path.is_file() and not (set(path.relative_to(product).parts) & SKIP_DIRS):
            rel = path.relative_to(product).as_posix()
            if fnmatch.fnmatch(rel, pattern) or fnmatch.fnmatch(rel, pattern.replace("/**", "/*")):
                out.append(path)
        if len(out) >= MAX_FILES:
            break
    return out


def fingerprints(product: Path, patterns: list[str]) -> dict[str, str]:
    result: dict[str, str] = {}
    for pattern in patterns:
        for path in _files(product, str(pattern)):
            result[path.relative_to(product).as_posix()] = sha256(path)
    return result


def record(product: Path, owns: list[str], reads: list[str], commit: str | None) -> dict[str, Any]:
    return {"commit": commit, "outputs": fingerprints(product, owns), "inputs": fingerprints(product, reads)}


def drift(product: Path, recorded: dict[str, str]) -> list[str]:
    changed = []
    for rel, digest in recorded.items():
        path = product / rel
        if not path.is_file():
            changed.append(f"{rel} (removed)")
        elif sha256(path) != digest:
            changed.append(rel)
    return changed


def stale_tasks(run_id: int, product: Path) -> list[dict[str, Any]]:
    """Passed tasks whose inputs changed after they finished."""
    out = []
    with session_scope() as s:
        nodes = list(s.scalars(select(Node).where(Node.run_id == run_id, Node.status == "passed")))
        for n in nodes:
            ev = (n.params or {}).get("evidence") or {}
            changed = drift(product, ev.get("inputs") or {})
            if changed:
                out.append({"key": n.key, "title": n.title, "changed_inputs": changed[:20]})
    return out


def report(run_id: int, product: Path) -> dict[str, Any]:
    with session_scope() as s:
        nodes = list(s.scalars(select(Node).where(Node.run_id == run_id)))
        tasks = [{"key": n.key, "status": n.status, "commit": ((n.params or {}).get("evidence") or {}).get("commit"),
                  "outputs": len(((n.params or {}).get("evidence") or {}).get("outputs") or {}),
                  "inputs": len(((n.params or {}).get("evidence") or {}).get("inputs") or {}),
                  "playbook_version": (n.params or {}).get("playbook_version")}
                 for n in nodes if n.handler == "agent"]
    return {"tasks": tasks, "stale": stale_tasks(run_id, product)}
