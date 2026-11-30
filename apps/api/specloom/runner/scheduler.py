"""Which tasks start next, and the plan views (docs/specs/architecture.md §Scheduler).

Pure functions over node rows, so they are easy to test and identical on every worker:

- dependencies: a normal edge needs the upstream task to pass (or be skipped/deferred); a `complete` edge
  (params.complete_deps) only needs it to have finished, whatever the outcome — used by retros and reports
- named locks (params.locks): two tasks holding the same lock never run together (one migration at a time, one
  deploy per environment, one merge at a time)
- write paths (owns): tasks whose files overlap never run together
- wait nodes (handler approval / wait) do not take a parallel slot: they are not work, they are waiting
- order: longest remaining critical path first (params.estimate_h), then wave, then key
"""

from __future__ import annotations

from collections.abc import Iterable
from dataclasses import dataclass, field
from typing import Any, Protocol

TERMINAL = {"passed", "failed", "skipped", "deferred"}
DONE_OK = {"passed", "skipped", "deferred"}
WAIT_HANDLERS = {"approval", "wait"}
DEFAULT_ESTIMATE_H = {"agent": 1.0, "gate": 0.1, "approval": 0.0, "wait": 0.0}


class NodeLike(Protocol):
    key: str
    wave: int
    handler: str
    status: str
    depends_on: list
    owns: list
    params: dict


def complete_deps(node: NodeLike) -> set[str]:
    return set((node.params or {}).get("complete_deps") or [])


def locks(node: NodeLike) -> set[str]:
    return set((node.params or {}).get("locks") or [])


def estimate(node: NodeLike) -> float:
    value = (node.params or {}).get("estimate_h")
    if value is None:
        return DEFAULT_ESTIMATE_H.get(node.handler, 1.0)
    try:
        return max(0.0, float(value))
    except (TypeError, ValueError):
        return 1.0


def deps_met(node: NodeLike, status: dict[str, str]) -> bool:
    soft = complete_deps(node)
    for dep in node.depends_on:
        state = status.get(dep)
        if dep in soft:
            if state not in TERMINAL:
                return False
        elif state not in DONE_OK:
            return False
    return True


def unmet(node: NodeLike, status: dict[str, str]) -> list[str]:
    soft = complete_deps(node)
    return [d for d in node.depends_on
            if status.get(d) not in (TERMINAL if d in soft else DONE_OK)]


def blocked_by_failure(node: NodeLike, status: dict[str, str]) -> bool:
    """A normal edge from a failed or skipped task means this task can never run (complete edges do not)."""
    soft = complete_deps(node)
    return any(status.get(d) in ("failed", "skipped") for d in node.depends_on if d not in soft)


def remaining_path(nodes: Iterable[NodeLike]) -> dict[str, float]:
    """Hours from the start of each task to the end of the run along its longest chain of successors."""
    items = {n.key: n for n in nodes}
    children: dict[str, list[str]] = {k: [] for k in items}
    for n in items.values():
        for d in n.depends_on:
            if d in children:
                children[d].append(n.key)
    memo: dict[str, float] = {}

    def walk(key: str, seen: frozenset[str]) -> float:
        if key in memo:
            return memo[key]
        if key in seen:  # cycles are rejected by the compiler; never loop here
            return 0.0
        node = items[key]
        own = 0.0 if node.status in TERMINAL else estimate(node)
        tail = max((walk(c, seen | {key}) for c in children[key]), default=0.0)
        memo[key] = own + tail
        return memo[key]

    for key in items:
        walk(key, frozenset())
    return memo


@dataclass
class Pick:
    start: list[str] = field(default_factory=list)  # work: takes a parallel slot
    wait: list[str] = field(default_factory=list)  # approvals / wait nodes to open: no slot
    held: dict[str, str] = field(default_factory=dict)  # key -> why it is ready but not started


def pick(nodes: list[Any], running: set[str], owns_of: dict[str, list[str]], max_parallel: int,
         overlap) -> Pick:
    """Choose what to start now. `overlap(a, b)` says whether two glob lists can touch the same file."""
    status = {n.key: n.status for n in nodes}
    path = remaining_path(nodes)
    by_key = {n.key: n for n in nodes}
    held_locks = {lock for k in running if k in by_key for lock in locks(by_key[k])}
    busy_paths = [p for k in running for p in owns_of.get(k, [])]
    result = Pick()
    slots = max_parallel - len(running)
    ready = [n for n in nodes if n.status == "pending" and n.key not in running and deps_met(n, status)]
    ready.sort(key=lambda n: (-path.get(n.key, 0.0), n.wave, n.key))
    for node in ready:
        if node.handler in WAIT_HANDLERS:
            result.wait.append(node.key)
            continue
        if slots <= 0:
            result.held[node.key] = "parallel limit reached"
            continue
        clash = locks(node) & held_locks
        if clash:
            result.held[node.key] = f"waiting for lock {sorted(clash)[0]}"
            continue
        if node.owns and overlap(node.owns, busy_paths):
            result.held[node.key] = "another task is writing the same files"
            continue
        result.start.append(node.key)
        held_locks |= locks(node)
        busy_paths += list(node.owns or [])
        slots -= 1
    return result


# ---------------------------------------------------------------------------- plan views


def plan(nodes: list[Any]) -> dict[str, Any]:
    """Waves, the critical path and each task's slack (hours it can slip without delaying the run)."""
    items = {n.key: n for n in nodes}
    remaining = remaining_path(nodes)
    earliest: dict[str, float] = {}

    def start_of(key: str, seen: frozenset[str] = frozenset()) -> float:
        if key in earliest:
            return earliest[key]
        if key in seen:
            return 0.0
        node = items[key]
        earliest[key] = max((start_of(d, seen | {key}) + (0.0 if items[d].status in TERMINAL else estimate(items[d]))
                             for d in node.depends_on if d in items), default=0.0)
        return earliest[key]

    for key in items:
        start_of(key)
    total = max((earliest[k] + remaining[k] for k in items), default=0.0)
    slack = {k: round(total - earliest[k] - remaining[k], 3) for k in items}
    # walk the critical chain from the task with zero slack and the longest remaining path
    critical: list[str] = []
    candidates = [k for k in items if not items[k].depends_on or all(d not in items for d in items[k].depends_on)]
    current = max(candidates, key=lambda k: remaining[k], default=None)
    while current is not None:
        critical.append(current)
        children = [n.key for n in nodes if current in n.depends_on]
        current = max(children, key=lambda k: remaining[k], default=None) if children else None
    waves: dict[int, list[str]] = {}
    for n in sorted(nodes, key=lambda n: (n.wave, n.key)):
        waves.setdefault(n.wave, []).append(n.key)
    return {
        "remaining_hours": round(total, 2),
        "critical_path": critical,
        "waves": [{"wave": w, "tasks": keys} for w, keys in sorted(waves.items())],
        "tasks": [{"key": k, "estimate_h": estimate(items[k]), "earliest_start_h": round(earliest[k], 2),
                   "slack_h": slack[k], "critical": slack[k] <= 1e-6, "locks": sorted(locks(items[k])),
                   "status": items[k].status} for k in items],
    }
