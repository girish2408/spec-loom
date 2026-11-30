"""Human control over single tasks, with hard refusals (docs/specs/governance.md §Control).

Actions on one task of a run:
    start     run it now (only if its dependencies are met)
    skip      mark it skipped (its dependents will skip too)
    defer     move it to a later release (release slicing); dependents continue without it
    resolve   close a wait node (review window / external dependency) as resolved or failed
    confirm   confirm manual asks of an external dependency (counted as unproven)
    reopen    put a failed, skipped or deferred task back to pending

Refusals are hard: starting, skipping or deferring a task whose dependencies are not met is refused with the list of
unmet dependencies. `force: true` overrides it, and the override is written to the product ledger as a Deviation
with the reason, so it is visible to every later reviewer.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

from sqlalchemy import select

from . import governance, waits
from .db import session_scope
from .models import Node, Project, Run
from .runner import scheduler

ACTIONS = ("start", "skip", "defer", "resolve", "confirm", "reopen")
NEEDS_DEPS = {"start", "skip", "defer"}


class Refused(Exception):
    def __init__(self, message: str, unmet: list[str] | None = None) -> None:
        super().__init__(message)
        self.unmet = unmet or []


def _product(s, run: Run) -> Path:
    project = s.get(Project, run.project_id)
    return Path(project.workspace_path) if project else Path(".")


def act(run_id: int, key: str, action: str, actor: str, reason: str = "", force: bool = False,
        outcome: str = "resolved", confirm: list[str] | None = None) -> dict[str, Any]:
    if action not in ACTIONS:
        raise Refused(f"Unknown action {action}")
    with session_scope() as s:
        run = s.get(Run, run_id)
        nodes = list(s.scalars(select(Node).where(Node.run_id == run_id)))
        node = next((n for n in nodes if n.key == key), None)
        if run is None or node is None:
            raise KeyError(key)
        product = _product(s, run)
        status = {n.key: n.status for n in nodes}
        unmet = scheduler.unmet(node, status)
        if action in NEEDS_DEPS and unmet and not force:
            raise Refused(f"Refused: {key} depends on unfinished tasks ({', '.join(unmet)}). Finish them first, or "
                          "repeat with force=true and a reason (recorded as a Deviation).", unmet)
        if force and not reason.strip():
            raise Refused("A forced action needs a reason: it is recorded in the ledger")
        if action in ("skip", "defer") and not reason.strip():
            raise Refused(f"Say why you {action} this task: it is recorded in the ledger")
        if action == "start":
            if node.status not in ("pending", "failed", "skipped", "deferred"):
                raise Refused(f"{key} is {node.status}")
            node.status, node.attempts = "pending", 0
            if unmet:  # forced: drop the unmet edges for this task only
                node.depends_on = [d for d in node.depends_on if d not in unmet]
        elif action == "skip":
            node.status, node.summary = "skipped", f"Skipped by {actor}: {reason}"
        elif action == "defer":
            node.status, node.summary = "deferred", f"Deferred to a later release by {actor}: {reason}"
        elif action == "reopen":
            if node.status not in ("failed", "skipped", "deferred"):
                raise Refused(f"Only failed, skipped or deferred tasks can be reopened ({key} is {node.status})")
            node.status, node.attempts = "pending", 0
        elif action in ("resolve", "confirm"):
            if node.handler != "wait":
                raise Refused(f"{key} is not a wait node")
            if outcome not in ("resolved", "failed", "deferred"):
                raise Refused("outcome must be resolved, failed or deferred")
            node.params = waits.resolve(product, run_id, node, outcome, actor, reason,
                                        confirm if action == "confirm" else None)
        title = node.title
        result: dict[str, Any] = {"key": key, "status": node.status, "action": action}
    if force and unmet:
        governance.append(str(product), "deviation", f"Forced {action}: {title}",
                          detail={"node": key, "unmet": unmet, "reason": reason, "run": run_id},
                          status="accepted", actor=actor, run_id=run_id)
        result["deviation"] = True
    elif action in ("skip", "defer"):
        governance.append(str(product), "deviation", f"{action.capitalize()}: {title}",
                          detail={"node": key, "reason": reason, "run": run_id}, status="accepted", actor=actor,
                          run_id=run_id)
        result["deviation"] = True
    return result


def slice_release(run_id: int, keep: list[str], actor: str, reason: str) -> dict[str, Any]:
    """Release slicing: build only these stories now; the other story tasks are deferred (one Deviation)."""
    if not reason.strip():
        raise Refused("Say why the release is sliced: it is recorded in the ledger")
    keep_set = {k.upper() for k in keep}
    deferred = []
    with session_scope() as s:
        run = s.get(Run, run_id)
        if run is None:
            raise KeyError(run_id)
        product = _product(s, run)
        for node in s.scalars(select(Node).where(Node.run_id == run_id)):
            story = str((node.params or {}).get("story") or "").upper()
            if story and story not in keep_set and node.status == "pending":
                node.status, node.summary = "deferred", f"Not in this release slice ({reason})"
                deferred.append(node.key)
    if not deferred:
        raise Refused("No pending story tasks outside the slice (stories are split into tasks once the requirements "
                      "baseline is frozen)")
    governance.append(str(product), "deviation", f"Release sliced: building {', '.join(sorted(keep_set))} now",
                      detail={"deferred_tasks": deferred, "reason": reason, "run": run_id}, status="accepted",
                      actor=actor, run_id=run_id)
    return {"deferred": deferred, "kept": sorted(keep_set)}


def plan(run_id: int) -> dict[str, Any]:
    with session_scope() as s:
        nodes = list(s.scalars(select(Node).where(Node.run_id == run_id)))
        if not nodes:
            raise KeyError(run_id)
        return scheduler.plan(nodes)
