"""Per-task acceptance checks: the "check" half of every task's do -> check -> fix loop.

A task is only marked passed when all of these hold. Anything that fails is sent back to the same agent as
feedback for the next iteration (architecture.md §4.7).
"""

from __future__ import annotations

import asyncio
import fnmatch
from pathlib import Path
from typing import Any

from .. import workspace
from .gates import _sh

# Files gates write themselves; never counted as an agent's out-of-scope change.
GATE_WRITTEN = ["docs/spec/VERSION", "docs/spec/contracts/VERSION", "docs/spec/compliance-report.md",
                "docs/spec/assessment/**"]


def _owned(rel: str, patterns: list[str]) -> bool:
    return any(rel == p or fnmatch.fnmatch(rel, p) for p in patterns)


def _non_empty(path: Path) -> bool:
    return path.is_file() and path.stat().st_size > 0


def check_outputs(product_dir: Path, owns: list[str]) -> list[str]:
    problems: list[str] = []
    literal = [o for o in owns if "*" not in o]
    globs = [o for o in owns if "*" in o]
    for rel in literal:
        if not _non_empty(product_dir / rel):
            problems.append(f"Required output `{rel}` is missing or empty.")
    if globs:
        prefixes = [g.split("*")[0].rstrip("/") for g in globs]
        found = any(
            (product_dir / pre).is_dir() and any(p.is_file() for p in (product_dir / pre).rglob("*"))
            for pre in prefixes if pre
        )
        if not found:
            problems.append(f"No files were produced under {', '.join(f'`{g}`' for g in globs)}.")
    return problems


def check_sections(product_dir: Path, sections: dict[str, list[str]]) -> list[str]:
    problems: list[str] = []
    for rel, headings in (sections or {}).items():
        path = product_dir / rel
        if not path.is_file():
            continue  # already reported by check_outputs
        lines = [ln.strip().lower() for ln in path.read_text("utf-8", errors="replace").splitlines()]
        for heading in headings:
            if not any(ln.startswith(heading.lower()) for ln in lines):
                problems.append(f"`{rel}` is missing the section `{heading}`.")
    return problems


def uncommitted(product_dir: Path) -> list[str]:
    out = workspace.git(product_dir, "status", "--porcelain", "--untracked-files=all", check=False).stdout
    paths: list[str] = []
    for line in out.splitlines():
        rel = line[3:].strip().strip('"')
        if " -> " in rel:
            rel = rel.split(" -> ", 1)[1]
        if rel:
            paths.append(rel)
    return paths


def out_of_scope(paths: list[str], allowed: list[str]) -> list[str]:
    """Changed files that no running task owns.

    Order matters: take `paths` first, then read who is running. Any file in `paths` was written by a task that
    is still `running` (tasks only stop running after they commit, and committing needs the lock we hold).
    """
    return [p for p in paths if not _owned(p, allowed + GATE_WRITTEN)]


def revert_paths(product_dir: Path, paths: list[str]) -> None:
    """Undo an agent's changes outside its owned paths (Constitution Article IV)."""
    for rel in paths:
        tracked = workspace.git(product_dir, "ls-files", "--error-unmatch", "--", rel, check=False).returncode == 0
        if tracked:
            workspace.git(product_dir, "checkout", "--", rel, check=False)
        else:
            target = (product_dir / rel).resolve()
            if product_dir.resolve() in target.parents and target.is_file():
                target.unlink()


async def check_lane_commands(product_dir: Path, stack: dict[str, Any], lane: str) -> list[str]:
    """Run the lane's lint and test commands from the stack pack (real harnesses only)."""
    cfg = stack.get("lanes", {}).get(lane, {})
    problems: list[str] = []
    for kind in ("lint", "test"):
        cmd = cfg.get(kind)
        if not cmd:
            continue
        code, out = await _sh(cmd, product_dir)
        if code != 0:
            tail = "\n".join(out.splitlines()[-30:])
            problems.append(f"`{cmd}` failed (exit {code}):\n{tail}")
            break
    return problems


async def verify_task(
    product_dir: Path, owns: list[str], params: dict[str, Any], stack: dict[str, Any], lane: str, simulated: bool
) -> list[str]:
    problems = await asyncio.to_thread(check_outputs, product_dir, owns)
    problems += await asyncio.to_thread(check_sections, product_dir, params.get("sections") or {})
    code_lane = lane in stack.get("lanes", {}) and lane not in ("docs", "infra")
    if not problems and code_lane and not simulated:
        problems += await check_lane_commands(product_dir, stack, lane)
    return problems
