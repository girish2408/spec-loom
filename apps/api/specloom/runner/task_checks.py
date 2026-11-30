"""Per-task acceptance checks: the "check" half of every task's do -> check -> fix loop.

A task is only marked passed when all of these hold. Anything that fails is sent back to the same agent as
feedback for the next iteration (architecture.md §4.7).
"""

from __future__ import annotations

import asyncio
import fnmatch
import re
from pathlib import Path
from typing import Any

from .gates import _sh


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


MIN_SECTION_WORDS = 40
FEATURE_RE = re.compile(r"\bF(\d{2,3})\b")
STORY_RE = re.compile(r"\bUS-(\d{2,3})\b")


def section_bodies(text: str) -> dict[str, str]:
    """Map each markdown heading line (lower-case) to the text under it, up to the next heading of any level."""
    bodies: dict[str, list[str]] = {}
    current: str | None = None
    for line in text.splitlines():
        if line.lstrip().startswith("#"):
            current = line.strip().lower()
            bodies.setdefault(current, [])
        elif current is not None:
            bodies[current].append(line)
    return {k: "\n".join(v) for k, v in bodies.items()}


def check_sections(product_dir: Path, sections: dict[str, list[str]]) -> list[str]:
    """Required headings exist AND carry real content (enterprise.md §4)."""
    problems: list[str] = []
    for rel, headings in (sections or {}).items():
        path = product_dir / rel
        if not path.is_file():
            continue  # already reported by check_outputs
        bodies = section_bodies(path.read_text("utf-8", errors="replace"))
        for heading in headings:
            match = next((k for k in bodies if k.startswith(heading.lower())), None)
            if match is None:
                problems.append(f"`{rel}` is missing the section `{heading}`.")
                continue
            words = len(re.findall(r"\w+", bodies[match]))
            nested = [k for k in bodies if k.startswith("#" * (heading.count("#") + 1) + " ")]
            if words < MIN_SECTION_WORDS and not nested:
                problems.append(f"`{rel}` section `{heading}` has only {words} words; write at least "
                                f"{MIN_SECTION_WORDS} words of real content.")
    return problems


def check_stories(product_dir: Path, rel: str) -> list[str]:
    """Every feature F.. has a story US-.., and every story has acceptance criteria."""
    path = product_dir / rel
    if not path.is_file():
        return []
    text = path.read_text("utf-8", errors="replace")
    features = sorted(set(FEATURE_RE.findall(text)))
    stories = sorted(set(STORY_RE.findall(text)))
    problems: list[str] = []
    if not features:
        problems.append(f"`{rel}` lists no features with ids F01, F02, …")
    if not stories:
        problems.append(f"`{rel}` lists no user stories with ids US-01, US-02, …")
        return problems
    story_blocks = {story: m.group(1) for story in stories
                    if (m := re.search(rf"\bUS-{story}\b(.*?)(?=\bUS-\d{{2,3}}\b|\Z)", text, re.S))}
    covered = {f for block in story_blocks.values() for f in FEATURE_RE.findall(block)}
    for feature in features:
        if feature not in covered:
            problems.append(f"Feature F{feature} is not referenced by any user story (write e.g. 'US-07 (F{feature})').")
    for story in stories:
        block = re.search(rf"\bUS-{story}\b(.*?)(?=\bUS-\d{{2,3}}\b|\Z)", text, re.S)
        if block and not re.search(r"acceptance|given .* when .* then", block.group(1), re.I | re.S):
            problems.append(f"Story US-{story} has no acceptance criteria.")
    return problems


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
    for rel in params.get("story_files") or []:
        problems += await asyncio.to_thread(check_stories, product_dir, rel)
    code_lane = lane in stack.get("lanes", {}) and lane not in ("docs", "infra")
    if not problems and code_lane and not simulated:
        problems += await check_lane_commands(product_dir, stack, lane)
    if not problems and not simulated:
        problems += await exit_verification(product_dir, params.get("exit_verification") or [])
    return problems


async def exit_verification(product_dir: Path, commands: list[str]) -> list[str]:
    """The playbook's own proof that the task is done (every playbook has at least one)."""
    problems: list[str] = []
    for cmd in commands:
        if "<" in cmd and ">" in cmd and "<<" not in cmd:  # an unfilled placeholder: nothing to run
            continue
        code, out = await _sh(cmd, product_dir)
        if code != 0:
            tail = "\n".join(out.splitlines()[-20:])
            problems.append(f"Exit verification failed: `{cmd}` (exit {code})\n{tail}")
    return problems
