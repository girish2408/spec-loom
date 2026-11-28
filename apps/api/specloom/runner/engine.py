"""Parallel graph runner. See docs/specs/architecture.md §4.

Runs in the API process in v0.1. All state is persisted after every transition, so a run survives a restart
(as `interrupted`) and can be resumed from the portal.
"""

from __future__ import annotations

import asyncio
import logging
import os
import threading
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from sqlalchemy import func, select

from .. import packs, workspace
from ..db import session_scope
from ..harness import TaskEnvelope, get_harness
from ..models import Approval, Event, Node, Project, Run
from .gates import GateContext, run_gate
from .task_checks import out_of_scope, revert_paths, uncommitted, verify_task

log = logging.getLogger("specloom.runner")

TERMINAL = {"passed", "failed", "skipped"}
DONE_OK = {"passed", "skipped"}
TASK_LOOPS = max(1, int(os.environ.get("SPECLOOM_TASK_LOOPS", "3")))
TIER_ESTIMATE_USD = {"frontier": 1.50, "standard": 0.80, "cheap": 0.10}
_seq_lock = threading.Lock()


def now() -> datetime:
    return datetime.now(UTC)


def emit_event(run_id: int, message: str, level: str = "info", node_key: str | None = None) -> None:
    with _seq_lock, session_scope() as s:
        seq = (s.scalar(select(func.max(Event.seq)).where(Event.run_id == run_id)) or 0) + 1
        s.add(Event(run_id=run_id, seq=seq, node_key=node_key, level=level, message=message[:4000]))


def globs_overlap(a: list[str], b: list[str]) -> bool:
    """Conservative overlap test on the literal prefix before the first wildcard."""
    def prefix(glob: str) -> str:
        return glob.split("*")[0]

    for x in a:
        for y in b:
            px, py = prefix(x), prefix(y)
            if px.startswith(py) or py.startswith(px):
                return True
    return False


class RunManager:
    def __init__(self) -> None:
        self._tasks: dict[int, asyncio.Task[None]] = {}
        self._wake: dict[int, asyncio.Event] = {}
        self._paused: set[int] = set()
        self._cancelled: set[int] = set()

    # ------------------------------------------------------------------ public API

    def is_active(self, run_id: int) -> bool:
        task = self._tasks.get(run_id)
        return task is not None and not task.done()

    def start(self, run_id: int) -> None:
        if self.is_active(run_id):
            return
        self._paused.discard(run_id)
        self._cancelled.discard(run_id)
        with session_scope() as s:
            run = s.get(Run, run_id)
            if run is None:
                raise KeyError(run_id)
            for node in s.scalars(select(Node).where(Node.run_id == run_id, Node.status == "running")):
                node.status = "pending"
            if run.started_at is None:
                run.started_at = now()
            run.status = "running"
            run.finished_at = None
            run.error = None
        self._wake[run_id] = asyncio.Event()
        self._tasks[run_id] = asyncio.create_task(self._loop(run_id), name=f"run-{run_id}")

    def resume(self, run_id: int) -> None:
        with session_scope() as s:
            for node in s.scalars(select(Node).where(Node.run_id == run_id)):
                if node.status in ("failed", "skipped", "running"):
                    node.status = "pending"
                    node.attempts = 0
            for appr in s.scalars(select(Approval).where(Approval.run_id == run_id, Approval.status == "rejected")):
                appr.status = "pending"
        emit_event(run_id, "Run resumed")
        self.start(run_id)

    def pause(self, run_id: int) -> None:
        self._paused.add(run_id)
        self.notify(run_id)
        emit_event(run_id, "Pause requested: running tasks will finish, no new tasks start")

    def cancel(self, run_id: int) -> None:
        self._cancelled.add(run_id)
        self.notify(run_id)

    def notify(self, run_id: int) -> None:
        if event := self._wake.get(run_id):
            event.set()

    async def shutdown(self) -> None:
        live = [t for t in self._tasks.values() if not t.done()]
        for task in live:
            task.cancel()
        if live:
            await asyncio.gather(*live, return_exceptions=True)
        self._tasks.clear()
        self._wake.clear()

    @staticmethod
    def recover_interrupted() -> int:
        """Called at startup: runs that were live when the process stopped become `interrupted`."""
        count = 0
        with session_scope() as s:
            for run in s.scalars(select(Run).where(Run.status.in_(("running", "waiting")))):
                run.status = "interrupted"
                count += 1
        return count

    # ------------------------------------------------------------------ scheduler loop

    async def _loop(self, run_id: int) -> None:
        running: dict[str, asyncio.Task[None]] = {}
        try:
            ctx = self._context(run_id)
            emit_event(run_id, f"Run started with harness '{ctx['harness_id']}', max {ctx['max_parallel']} parallel")
            while True:
                if run_id in self._cancelled:
                    for task in running.values():
                        task.cancel()
                    await asyncio.gather(*running.values(), return_exceptions=True)
                    self._finish(run_id, "cancelled", "Cancelled by user")
                    return
                nodes = self._nodes(run_id)
                self._apply_approvals(run_id, nodes)
                self._propagate_skips(run_id, nodes)
                status = {n.key: n.status for n in nodes}

                if all(s in TERMINAL for s in status.values()):
                    failed = [k for k, s in status.items() if s == "failed"]
                    if failed:
                        self._finish(run_id, "failed", f"Failed: {', '.join(failed[:5])}")
                    else:
                        self._finish(run_id, "passed", None)
                    return

                paused = run_id in self._paused
                if not paused:
                    for node in sorted(nodes, key=lambda n: (n.wave, n.key)):
                        if len(running) >= ctx["max_parallel"]:
                            break
                        if node.status != "pending" or node.key in running:
                            continue
                        if not all(status.get(d) in DONE_OK for d in node.depends_on):
                            continue
                        busy = [o for k, t in running.items() for o in ctx["owns"].get(k, [])]
                        if node.owns and globs_overlap(node.owns, busy):
                            continue
                        if node.handler == "approval":
                            self._open_approval(run_id, node)
                            continue
                        self._set_node(run_id, node.key, status="running", started_at=now(),
                                       attempts=node.attempts + 1)
                        running[node.key] = asyncio.create_task(self._execute(run_id, node.key, ctx))

                if paused and not running:
                    self._finish(run_id, "paused", None, final=False)
                    return

                waiting = any(n.status == "waiting" for n in self._nodes(run_id))
                self._set_run(run_id, status="waiting" if (waiting and not running) else "running")

                wake = self._wake[run_id]
                wake.clear()
                waiters: set[asyncio.Future[Any]] = set(running.values())
                waiters.add(asyncio.ensure_future(wake.wait()))
                done, pending = await asyncio.wait(waiters, timeout=1.5, return_when=asyncio.FIRST_COMPLETED)
                for fut in pending:
                    if fut not in running.values():
                        fut.cancel()
                for key in [k for k, t in running.items() if t.done()]:
                    finished = running.pop(key)
                    exc = None if finished.cancelled() else finished.exception()
                    if exc:
                        log.exception("node %s crashed", key, exc_info=exc)
                        self._fail_or_retry(run_id, key, f"Crashed: {exc}")
        except asyncio.CancelledError:
            for task in running.values():
                task.cancel()
            raise
        except Exception as exc:  # pragma: no cover - defensive
            log.exception("run %s crashed", run_id)
            self._finish(run_id, "failed", f"Runner error: {exc}")

    # ------------------------------------------------------------------ node execution

    async def _execute(self, run_id: int, key: str, ctx: dict[str, Any]) -> None:
        with session_scope() as s:
            node = s.scalar(select(Node).where(Node.run_id == run_id, Node.key == key))
            assert node is not None
            n = {c: getattr(node, c) for c in ("key", "title", "role", "lane", "tier", "handler", "check",
                                                 "instructions", "owns", "params", "attempts", "max_attempts")}

        async def emit(level: str, message: str) -> None:
            await asyncio.to_thread(emit_event, run_id, message, level, key)

        product_dir: Path = ctx["product_dir"]
        if n["handler"] == "gate":
            await emit("info", f"Gate started: {n['title']}")
            gate_ctx = GateContext(
                product_dir=product_dir, source_dir=ctx["source_dir"],
                params={**(n["params"] or {}), "features": ctx["product"].get("features", [])},
                stack=ctx["stack"], guardrails=ctx["guardrails"], org=ctx["org"],
                simulated=ctx["harness_id"] == "simulated", branch=ctx["branch"],
                run_results={x.key: x.status for x in self._nodes(run_id)},
            )
            try:
                result = await run_gate(n["check"] or "", gate_ctx, emit)
            except Exception as exc:  # gates fail closed
                result = type("R", (), {"ok": False, "summary": f"Gate error: {exc}"})()
            if self._stale(run_id, key):
                return
            if result.ok:
                self._set_node(run_id, key, status="passed", summary=result.summary, finished_at=now())
                await emit("info", f"Gate passed: {result.summary}")
                return
            await emit("error", f"Gate failed: {result.summary}")
            loop = await asyncio.to_thread(self._start_fix_loop, run_id, key, result.summary)
            if loop:
                await emit("warn", loop)
                return
            has_loop = bool((n["params"] or {}).get("fix_targets"))
            self._set_node(run_id, key, status="failed", finished_at=now(),
                           summary=result.summary + (" (no fix loops left)" if has_loop else ""))
            if has_loop:
                await emit("error", "Converge loop exhausted: no fix loops left, the run stops here")
            return

        # agent node: do -> check -> fix loop (architecture.md §4.7)
        harness = get_harness(ctx["harness_id"])
        simulated = ctx["harness_id"] == "simulated"
        base_params = dict(n["params"] or {})
        gate_feedback = base_params.get("feedback")
        problems: list[str] = []
        summary = ""
        for loop_no in range(1, TASK_LOOPS + 1):
            if not simulated:
                estimate = TIER_ESTIMATE_USD.get(n["tier"], 0.8)
                spent = self._spent(run_id)
                if spent + estimate > ctx["budget_usd"]:
                    self._set_node(run_id, key, status="failed", finished_at=now(),
                                   summary=f"Budget governor: ${spent:.2f} spent + ~${estimate:.2f} > ${ctx['budget_usd']:.2f}")
                    await emit("error", "Budget exceeded; task not started (Article IX)")
                    return
            feedback = "\n\n".join(filter(None, [
                gate_feedback,
                (f"Your previous attempt (loop {loop_no - 1}/{TASK_LOOPS}) did not pass its acceptance checks:\n"
                 + "\n".join(f"- {p}" for p in problems)) if problems else None,
            ]))
            params = {**base_params, "feedback": feedback} if feedback else {**base_params, "feedback": None}
            envelope = TaskEnvelope(
                node_key=key, title=n["title"], role=n["role"], lane=n["lane"], tier=n["tier"],
                instructions=n["instructions"], owns=n["owns"] or [], product=ctx["product"], stack=ctx["stack"],
                guardrails=ctx["guardrails"], org=ctx["org"], params=params,
                extra_dirs=[ctx["source_dir"]] if ctx["source_dir"] else [],
            )
            if loop_no > 1:
                await emit("warn", f"Task loop {loop_no}/{TASK_LOOPS}: fixing {len(problems)} problem(s)")
            try:
                result = await harness.run(envelope, product_dir, emit)
            except Exception as exc:
                await emit("error", f"Harness error: {exc}")
                self._fail_or_retry(run_id, key, f"Harness error: {exc}")
                return
            self._add_cost(run_id, key, result.cost_usd)
            if self._stale(run_id, key):
                await emit("debug", "Result discarded: this task was reset by a fix loop while it ran")
                return
            summary = result.summary
            if not result.ok:
                problems = [f"The agent reported a failure: {result.summary[:1500]}"]
            else:
                problems = await verify_task(product_dir, n["owns"] or [], base_params, ctx["stack"], n["lane"],
                                             simulated)
            self._record_loops(run_id, key, loop_no)
            if problems:
                for p in problems[:5]:
                    await emit("warn", f"Check failed: {p[:400]}")
                continue
            committed, stray = await self._commit_owned(run_id, product_dir, n["owns"] or [],
                                                        f"feat({n['lane']}): {n['title']}"[:200])
            if stray:
                await emit("warn", f"Reverted {len(stray)} change(s) outside owned paths: {', '.join(stray[:5])}")
            self._set_node(run_id, key, status="passed", finished_at=now(),
                           summary=(f"Passed its checks on loop {loop_no}/{TASK_LOOPS}.\n" + summary)[:4000])
            await emit("info", f"Done on loop {loop_no}/{TASK_LOOPS}{' (committed)' if committed else ''}: {n['title']}")
            return
        detail = "\n".join(f"- {p[:600]}" for p in problems)
        self._set_node(run_id, key, status="failed", finished_at=now(), attempts=999,
                       summary=f"Still failing after {TASK_LOOPS} task loops:\n{detail}")
        await emit("error", f"Task loop exhausted after {TASK_LOOPS} attempts; the run stops here")

    async def _commit_owned(self, run_id: int, product_dir: Path, owns: list[str], message: str) -> tuple[bool, list[str]]:
        """Revert changes no running task owns, then commit this task's owned paths."""
        async with workspace._commit_lock:
            changed = await asyncio.to_thread(uncommitted, product_dir)
            allowed = [o for node in self._nodes(run_id) if node.status == "running" for o in (node.owns or [])]
            stray = out_of_scope(changed, allowed + owns)
            if stray:
                await asyncio.to_thread(revert_paths, product_dir, stray)
            committed = await asyncio.to_thread(workspace._commit_sync, product_dir, owns, message)
        return committed, stray

    @staticmethod
    def _record_loops(run_id: int, key: str, loop_no: int) -> None:
        with session_scope() as s:
            node = s.scalar(select(Node).where(Node.run_id == run_id, Node.key == key))
            if node is not None:
                node.params = {**(node.params or {}), "task_loops_used": loop_no}

    def _stale(self, run_id: int, key: str) -> bool:
        """True when a fix loop reset this node while it was running; its result must be discarded."""
        return self._nodes_status(run_id, key) != "running"

    def _start_fix_loop(self, run_id: int, gate_key: str, failure: str) -> str | None:
        """Converge loop (architecture.md §4.6). Returns an event message, or None if no loop is possible."""
        with session_scope() as s:
            nodes = {n.key: n for n in s.scalars(select(Node).where(Node.run_id == run_id))}
            gate = nodes[gate_key]
            params = dict(gate.params or {})
            targets = [t for t in params.get("fix_targets", []) if t in nodes]
            used, limit = int(params.get("loops_used", 0)), int(params.get("max_loops", 0))
            if not targets or used >= limit:
                return None
            loop_no = used + 1
            children: dict[str, list[str]] = {}
            for node in nodes.values():
                for dep in node.depends_on or []:
                    children.setdefault(dep, []).append(node.key)
            reset, frontier = set(targets), list(targets)
            while frontier:
                for child in children.get(frontier.pop(), []):
                    if child not in reset:
                        reset.add(child)
                        frontier.append(child)
            feedback = f"Loop {loop_no}/{limit} — gate '{gate.title}' failed:\n{failure[:3000]}"
            for key in reset:
                node = nodes[key]
                node.status = "pending"
                node.attempts = 0
                node.finished_at = None
                if key in targets:
                    node.params = {**(node.params or {}), "feedback": feedback}
                    node.summary = f"Sent back by fix loop {loop_no}/{limit}"
                if node.handler == "approval":
                    for appr in s.scalars(select(Approval).where(Approval.run_id == run_id, Approval.node_key == key)):
                        s.delete(appr)
            gate.params = {**params, "loops_used": loop_no}
            gate.summary = f"Fix loop {loop_no}/{limit}: {failure[:500]}"
        return (f"Fix loop {loop_no}/{limit}: sending the failure back to {len(targets)} task(s) "
                f"({', '.join(sorted(targets)[:6])}); {len(reset)} task(s) will re-run")

    def _fail_or_retry(self, run_id: int, key: str, summary: str) -> None:
        with session_scope() as s:
            node = s.scalar(select(Node).where(Node.run_id == run_id, Node.key == key))
            assert node is not None
            if node.status != "running":
                return  # reset by a fix loop meanwhile
            if node.attempts < node.max_attempts:
                node.status = "pending"
                node.summary = f"Retrying after: {summary[:500]}"
                retry = True
            else:
                node.status = "failed"
                node.summary = summary[:4000]
                node.finished_at = now()
                retry = False
        emit_event(run_id, "Retrying task" if retry else "Task failed after retries", "warn" if retry else "error", key)

    # ------------------------------------------------------------------ approvals & skips

    def _open_approval(self, run_id: int, node: Node) -> None:
        if not node.required:
            self._set_node(run_id, node.key, status="passed", finished_at=now(),
                           summary="Auto-approved: not required at this autonomy level / Org Profile")
            emit_event(run_id, f"Auto-approved: {node.title}", node_key=node.key)
            return
        with session_scope() as s:
            existing = s.scalar(select(Approval).where(Approval.run_id == run_id, Approval.node_key == node.key))
            if existing is None:
                s.add(Approval(run_id=run_id, node_key=node.key, title=node.title,
                               approver_role=node.approver or "approver"))
        self._set_node(run_id, node.key, status="waiting")
        emit_event(run_id, f"Waiting for approval ({node.approver}): {node.title}", "warn", node.key)

    def _apply_approvals(self, run_id: int, nodes: list[Node]) -> None:
        waiting = {n.key for n in nodes if n.status == "waiting"}
        if not waiting:
            return
        with session_scope() as s:
            for appr in s.scalars(select(Approval).where(Approval.run_id == run_id)):
                if appr.node_key not in waiting or appr.status == "pending":
                    continue
                node = s.scalar(select(Node).where(Node.run_id == run_id, Node.key == appr.node_key))
                assert node is not None
                node.status = "passed" if appr.status == "approved" else "failed"
                node.summary = f"{appr.status.capitalize()}{': ' + appr.comment if appr.comment else ''}"
                node.finished_at = now()
        for n in nodes:
            if n.key in waiting:
                n.status = self._nodes_status(run_id, n.key)

    def _propagate_skips(self, run_id: int, nodes: list[Node]) -> None:
        status = {n.key: n.status for n in nodes}
        changed = True
        while changed:
            changed = False
            for n in nodes:
                if status[n.key] == "pending" and any(status.get(d) in ("failed", "skipped") for d in n.depends_on):
                    status[n.key] = "skipped"
                    n.status = "skipped"
                    changed = True
                    self._set_node(run_id, n.key, status="skipped", summary="Skipped: an upstream task failed")

    # ------------------------------------------------------------------ persistence helpers

    def _context(self, run_id: int) -> dict[str, Any]:
        with session_scope() as s:
            run = s.get(Run, run_id)
            assert run is not None
            project = s.get(Project, run.project_id)
            assert project is not None
            nodes = list(s.scalars(select(Node).where(Node.run_id == run_id)))
            intake = dict(project.intake or {})
            return {
                "harness_id": run.harness,
                "max_parallel": run.max_parallel,
                "budget_usd": run.budget_usd,
                "branch": run.branch,
                "product_dir": Path(project.workspace_path),
                "source_dir": Path(intake["_source_dir"]) if intake.get("_source_dir") else None,
                "product": {"name": project.name, "door": project.door, **intake},
                "stack": packs.get_stack(project.stack),
                "guardrails": packs.get_guardrails(project.guardrails),
                "org": packs.get_org_profile(project.org_profile),
                "owns": {n.key: list(n.owns or []) for n in nodes},
            }

    @staticmethod
    def _nodes(run_id: int) -> list[Node]:
        with session_scope() as s:
            return list(s.scalars(select(Node).where(Node.run_id == run_id)))

    @staticmethod
    def _nodes_status(run_id: int, key: str) -> str:
        with session_scope() as s:
            return s.scalar(select(Node.status).where(Node.run_id == run_id, Node.key == key)) or "pending"

    @staticmethod
    def _set_node(run_id: int, key: str, **fields: Any) -> None:
        with session_scope() as s:
            node = s.scalar(select(Node).where(Node.run_id == run_id, Node.key == key))
            assert node is not None
            for name, value in fields.items():
                setattr(node, name, value)

    @staticmethod
    def _set_run(run_id: int, **fields: Any) -> None:
        with session_scope() as s:
            run = s.get(Run, run_id)
            assert run is not None
            for name, value in fields.items():
                setattr(run, name, value)

    @staticmethod
    def _spent(run_id: int) -> float:
        with session_scope() as s:
            run = s.get(Run, run_id)
            return float(run.spent_usd) if run else 0.0

    @staticmethod
    def _add_cost(run_id: int, key: str, cost: float) -> None:
        if not cost:
            return
        with session_scope() as s:
            run = s.get(Run, run_id)
            node = s.scalar(select(Node).where(Node.run_id == run_id, Node.key == key))
            if run:
                run.spent_usd = float(run.spent_usd) + cost
            if node:
                node.cost_usd = float(node.cost_usd) + cost

    def _finish(self, run_id: int, status: str, error: str | None, final: bool = True) -> None:
        self._set_run(run_id, status=status, error=error, finished_at=now() if final else None)
        messages = {"passed": "Run completed successfully", "failed": f"Run failed. {error or ''}",
                    "cancelled": "Run cancelled", "paused": "Run paused"}
        emit_event(run_id, messages.get(status, status), "error" if status == "failed" else "info")


manager = RunManager()
