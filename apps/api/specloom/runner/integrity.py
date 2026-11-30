"""Evidence gates (docs/specs/governance.md §Evidence):

goal_coverage    no silent drop: every story in the frozen PRD was built, or explicitly deferred with a Deviation
test_integrity   agents may not make tests pass by weakening them: no deleted test files, no new skip markers,
                 no coverage drop since the run started
anti_regression  the product's executable checklist (docs/governance/anti-regression.yaml): every past failure
                 becomes a command that must keep passing
ledger_lint      the product ledger is append-only, hash-chained and every entry is complete
"""

from __future__ import annotations

import json
import re
from collections.abc import Awaitable, Callable
from pathlib import Path
from typing import Any

import yaml

from .. import governance, stories, workspace

Emit = Callable[[str, str], Awaitable[None]]
TEST_FILE = re.compile(r"(^|/)(tests?|__tests__|spec|e2e)/|(_test|\.test|\.spec|Test|Tests)\.[a-z]+$|(^|/)test_[^/]+\.py$")
SKIP_MARKER = re.compile(
    r"pytest\.mark\.skip|pytest\.skip\(|@unittest\.skip|\b(it|test|describe)\.(skip|only)\(|\bx(it|describe|test)\(|"
    r"@Disabled\b|@Ignore\b|\[Ignore\]|\[Fact\(Skip\s*=|t\.Skip\(")
COVERAGE_FILES = ("coverage/coverage-summary.json", "coverage.xml", "coverage.json")
REGRESSION_FILE = "docs/governance/anti-regression.yaml"


def run_base(run_id: int | None) -> str | None:
    if run_id is None:
        return None
    from ..db import session_scope
    from ..models import Run

    with session_scope() as s:
        run = s.get(Run, run_id)
        return run.base_commit if run else None


# ---------------------------------------------------------------------------- goal coverage


def goal_coverage(product_dir: Path, run_id: int | None) -> tuple[bool, str]:
    prd = stories.load(product_dir)
    if prd is None or not prd.stories:
        return False, "docs/spec/prd.md has no user stories: nothing proves the goal was met"
    from sqlalchemy import select

    from ..db import session_scope
    from ..models import Node

    with session_scope() as s:
        nodes = list(s.scalars(select(Node).where(Node.run_id == run_id))) if run_id else []
        deferred = {str((n.params or {}).get("story")) for n in nodes if n.status == "deferred"}
        per_story = any((n.params or {}).get("story") for n in nodes)
        built, dropped = stories.coverage(prd, nodes, deferred)
    if not per_story:
        return True, (f"{len(prd.stories)} stories built by feature group (no per-story breakdown); traceability "
                      "proves each has a test")
    if dropped:
        return False, (f"{len(dropped)} stor{'y was' if len(dropped) == 1 else 'ies were'} not built: "
                       f"{', '.join(dropped)}. Build them, or defer them explicitly (a ledger Deviation).")
    return True, f"All {len(prd.stories)} stories accounted for: {', '.join(built)}"


# ---------------------------------------------------------------------------- test integrity


def _coverage_pct(text: str, name: str) -> float | None:
    try:
        if name.endswith("coverage-summary.json"):
            return float(json.loads(text)["total"]["lines"]["pct"])
        if name.endswith("coverage.json"):
            return float(json.loads(text)["totals"]["percent_covered"])
        if m := re.search(r'line-rate="([0-9.]+)"', text):
            return float(m.group(1)) * 100
    except (ValueError, KeyError, TypeError, json.JSONDecodeError):
        return None
    return None


def test_integrity(product_dir: Path, base: str | None, ref: str = "HEAD", allowed: list[str] | None = None,
                   max_drop: float = 0.5) -> tuple[bool, list[str]]:
    """-> (ok, problems). `allowed` lists test paths a CR deliberately removed (recorded in the ledger)."""
    if not base or not (product_dir / ".git").exists():
        return True, []
    allowed_set = set(allowed or [])
    problems: list[str] = []
    deleted = workspace.git(product_dir, "diff", "--name-only", "--diff-filter=D", base, ref, check=False)
    for path in deleted.stdout.split():
        if TEST_FILE.search(path) and path not in allowed_set:
            problems.append(f"test file deleted: {path}")
    diff = workspace.git(product_dir, "diff", "-U0", base, ref, check=False).stdout
    current = ""
    for line in diff.splitlines():
        if line.startswith("+++ b/"):
            current = line[6:]
        elif line.startswith("+") and not line.startswith("+++") and TEST_FILE.search(current or ""):
            if SKIP_MARKER.search(line):
                problems.append(f"skip/only marker added in {current}: {line[1:].strip()[:120]}")
    for name in COVERAGE_FILES:
        before = workspace.git(product_dir, "show", f"{base}:{name}", check=False)
        after_path = product_dir / name
        if before.returncode != 0 or not after_path.is_file():
            continue
        old, new = _coverage_pct(before.stdout, name), _coverage_pct(after_path.read_text("utf-8"), name)
        if old is not None and new is not None and new < old - max_drop:
            problems.append(f"coverage dropped from {old:.1f}% to {new:.1f}% ({name})")
    return not problems, problems


# ---------------------------------------------------------------------------- anti-regression checklist


def load_checklist(product_dir: Path) -> tuple[list[dict[str, Any]], list[str]]:
    path = product_dir / REGRESSION_FILE
    if not path.is_file():
        return [], []
    try:
        data = yaml.safe_load(path.read_text("utf-8")) or []
    except yaml.YAMLError as exc:
        return [], [f"{REGRESSION_FILE} is not valid YAML: {exc}"]
    items = data.get("checks", []) if isinstance(data, dict) else data
    errors, checks = [], []
    for i, item in enumerate(items or [], 1):
        if not isinstance(item, dict) or not item.get("id") or not item.get("run") or not item.get("why"):
            errors.append(f"entry {i} needs id, why and run")
            continue
        checks.append(item)
    ids = [c["id"] for c in checks]
    errors += [f"duplicate id {x}" for x in sorted({x for x in ids if ids.count(x) > 1})]
    return checks, errors


# ---------------------------------------------------------------------------- ledger lint

REQUIRED_DETAIL = {"change_request": ["summary"], "deviation": ["reason"], "decision": []}
ALLOWED_STATUS = {
    "change_request": {"proposed", "approved", "rejected", "in_progress", "delivered", "failed", "cancelled"},
    "deviation": {"accepted", "proposed", "rejected"},
}


def ledger_lint(product_path: str | Path) -> list[str]:
    """Hash chain intact, sequence without gaps, required fields present, CR references resolvable."""
    problems: list[str] = []
    check = governance.verify(product_path)
    if not check.get("ok", False):
        problems.append(f"hash chain broken: {check.get('error') or check}")
    rows = governance.entries(product_path)
    seqs = [int(r.get("seq") or 0) for r in rows]
    if seqs and seqs != list(range(seqs[0], seqs[0] + len(seqs))):
        problems.append("sequence has gaps or repeats (entries were removed or edited)")
    refs = {r.get("ref") for r in rows}
    for r in rows:
        kind, ref, detail = r.get("kind"), r.get("ref"), r.get("detail") or {}
        if not r.get("title"):
            problems.append(f"{ref}: no title")
        for key in REQUIRED_DETAIL.get(str(kind), []):
            if not detail.get(key) and not (key == "summary" and r.get("title")):
                problems.append(f"{ref}: {kind} needs '{key}'")
        allowed = ALLOWED_STATUS.get(str(kind))
        if allowed and r.get("status") not in allowed:
            problems.append(f"{ref}: status '{r.get('status')}' is not one of {sorted(allowed)}")
        for cr in detail.get("cr_refs", []) or []:
            if cr not in refs:
                problems.append(f"{ref}: refers to {cr}, which is not in the ledger")
    return problems


# ---------------------------------------------------------------------------- delta-spec change requests

DELTA_SECTIONS = ("## ADDED", "## MODIFIED", "## REMOVED")


def delta_spec(product_dir: Path, rel: str) -> list[str]:
    """A CR's delta lists exactly what changes: ADDED / MODIFIED / REMOVED, by story and feature id."""
    path = product_dir / rel
    if not path.is_file():
        return [f"{rel} is missing"]
    text = path.read_text("utf-8", errors="replace")
    problems = [f"missing section '{h}' (write 'None.' if empty)" for h in DELTA_SECTIONS
                if not re.search(rf"^{re.escape(h)}\b", text, re.M | re.I)]
    prd = stories.load(product_dir)
    known = {st.id for st in prd.stories} if prd else set()
    modified = re.search(r"^## MODIFIED(.*?)(?=^## |\Z)", text, re.M | re.S | re.I)
    for sid in sorted(set(re.findall(r"US-\d+", modified.group(1) if modified else ""))):
        if known and sid not in known:
            problems.append(f"MODIFIED refers to {sid}, which is not in the PRD (modified stories keep their id)")
    return problems
