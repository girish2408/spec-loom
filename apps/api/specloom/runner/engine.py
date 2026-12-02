"""Parallel graph runner (architecture.md §4, enterprise.md §3).

Runs inside the worker process. All state is persisted after every transition; a worker that restarts resumes the
runs that were live. Every agent task works in its own Git worktree and every command runs in the task sandbox.
"""

from __future__ import annotations

import asyncio
import contextlib
import logging
import os
import re
import threading
from collections.abc import Iterator
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from sqlalchemy import func, select

from .. import governance, leases, packs, workspace
from ..db import session_scope
from ..harness import TaskEnvelope, get_harness
from ..models import Approval, Event, Node, Project, Run
from ..notify import notify
from . import scheduler
from .gates import GateContext, run_gate
from .scheduler import DONE_OK, TERMINAL  # noqa: F401 - re-exported; scheduler.py owns the rules
from .task_checks import verify_task

log = logging.getLogger("specloom.runner")


TASK_LOOPS = max(1, int(os.environ.get("SPECLOOM_TASK_LOOPS", "3")))
TIER_ESTIMATE_USD = {"frontier": 1.50, "standard": 0.80, "cheap": 0.10}
PROTECTED_PLAYBOOKS = {"T05", "T05-challenge", "T06", "T15"}  # architecture, threat model, review keep their tier
DOWNGRADE = {"frontier": "standard", "standard": "cheap"}


def effective_tier(tier: str, playbook: str | None, spent: float, budget: float, org: dict[str, Any]) -> str:
    """Budget-aware routing: past `models.downgrade_at` (default 80%) of the budget, step a tier down, except for
    the tasks where quality matters most."""
    share = float(((org or {}).get("models") or {}).get("downgrade_at", 0.8))
    if budget <= 0 or spent / budget < share or (playbook or "") in PROTECTED_PLAYBOOKS:
        return tier
    return DOWNGRADE.get(tier, tier)
_seq_lock = threading.Lock()

try:  # optional OpenTelemetry (enterprise.md §7)
    from opentelemetry import trace as _otel_trace

    _tracer: Any = _otel_trace.get_tracer("specloom")
except ImportError:  # pragma: no cover - optional dependency
    _tracer = None


@contextlib.contextmanager
def span(name: str, **attrs: Any) -> Iterator[None]:
    if _tracer is None or not os.environ.get("OTEL_EXPORTER_OTLP_ENDPOINT"):
        yield
        return
    with _tracer.start_as_current_span(name) as sp:  # pragma: no cover - needs a collector
        for key, value in attrs.items():
            sp.set_attribute(f"specloom.{key}", value)
        yield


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


DEPLOY_PLAYBOOKS = {"T17", "OP-rollback", "OP-destroy"}


def _deploy_scope(params: dict[str, Any], ctx: dict[str, Any]) -> dict[str, Any]:
    """Only deploy steps receive cloud credentials (and Docker, for 'This computer'). Every other task — including
    those that read untrusted code — gets the model key alone (enterprise.md §1, injection defence)."""
    if params.get("playbook") not in DEPLOY_PLAYBOOKS:
        return {"credentials": [], "docker_access": False}
    from ..sandbox import deploy_env

    try:
        cloud = packs.get_cloud(ctx["product"].get("deploy_target") or "local")
    except packs.PackError:
        return {"credentials": [], "docker_access": False}
    creds = deploy_env(cloud)
    if params.get("identity") == "admin":  # e.g. creating the landing zone; needs an approved ledger Decision
        from ..identity import admin_granted

        if not admin_granted(ctx["product_dir"], ctx.get("run_id"), params.get("_node_key", "")):
            raise PermissionError("This task asks for the admin identity, which needs an approved Decision in the "
                                  "ledger (Run → task → Grant admin identity). It runs as the deploy identity "
                                  "otherwise.")
        creds = [f"ADMIN_{c}" for c in creds]
    return {"credentials": creds, "docker_access": bool(cloud.get("docker_access"))}


SIGNIN_ERRORS = re.compile(
    r"(invalid api key|invalid x-api-key|authentication_error|fix external api key|oauth token (has )?expired|"
    r"please run /login|not logged in|invalid_api_key|incorrect api key|unauthorized|401 unauthori[sz]ed|"
    r"credit balance is too low|insufficient_quota|billing)", re.I)


def signin_error(text: str) -> str | None:
    """A sign-in or billing failure from the agent, explained, or None."""
    if not text or not SIGNIN_ERRORS.search(text):
        return None
    if re.search(r"credit balance|insufficient_quota|billing", text, re.I):
        return ("The agent's account has no credit left (billing). Add credit with the provider, or sign in another "
                "way in Settings → Keys, then press Resume.")
    return ("The coding agent could not sign in: the key or token was rejected. Check it in Settings → Keys "
            "(a Claude plan token starting sk-ant-oat belongs in CLAUDE_CODE_OAUTH_TOKEN, an API key starting "
            "sk-ant-api in ANTHROPIC_API_KEY), or choose another sign-in option there, then press Resume. "
            "Retrying cannot fix this, so the run stopped at once.")


class RunManager:
    def __init__(self) -> None:
        self._held: dict[int, dict[str, str]] = {}
        self._tasks: dict[int, asyncio.Task[None]] = {}
        self._wake: dict[int, asyncio.Event] = {}
        self._paused: set[int] = set()
        self._cancelled: set[int] = set()

    # ------------------------------------------------------------------ commands (called by the worker)

    def active_runs(self) -> list[int]:
        return [rid for rid, t in self._tasks.items() if not t.done()]

    def is_active(self, run_id: int) -> bool:
        task = self._tasks.get(run_id)
        return task is not None and not task.done()

    def start(self, run_id: int, force: bool = False) -> bool:
        if self.is_active(run_id):
            return True
        if not leases.claim(run_id, force=force):
            log.info("run %s is owned by worker %s", run_id, leases.owner(run_id))
            return False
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
            project = s.get(Project, run.project_id)
            if run.framework_version is None and project and Path(project.workspace_path).exists():
                from .. import trust  # reproducibility: which framework, packs and playbooks built this

                try:
                    data = trust.stamp(Path(project.workspace_path), project.org_profile, project.guardrails,
                                       project.stack)
                    run.framework_version = trust.label(data)
                except Exception:  # noqa: BLE001 - a stamp must never stop a run
                    log.exception("could not stamp framework version for run %s", run_id)
            if run.base_commit is None:  # test integrity compares against the product as it was before this run
                if project and (Path(project.workspace_path) / ".git").exists():
                    run.base_commit = workspace.head(Path(project.workspace_path), run.work_ref or "HEAD") or None
            run.status = "running"
            run.finished_at = None
            run.error = None
            run.heartbeat_at = now()
        self._wake[run_id] = asyncio.Event()
        self._tasks[run_id] = asyncio.create_task(self._loop(run_id), name=f"run-{run_id}")
        return True

    def resume(self, run_id: int) -> None:
        with session_scope() as s:
            for node in s.scalars(select(Node).where(Node.run_id == run_id)):
                # failing-only reopen: failed tasks and the ones skipped because of them; passed, deferred and
                # deliberately skipped tasks keep their result
                skipped_by_failure = node.status == "skipped" and node.summary.startswith("Skipped: an upstream")
                if node.status in ("failed", "running") or skipped_by_failure:
                    node.status = "pending"
                    node.attempts = 0
                    if node.handler == "approval":  # a rejected approval is asked again in a new round
                        node.params = {**(node.params or {}), "round": int((node.params or {}).get("round", 1)) + 1}
        emit_event(run_id, "Run resumed")
        self.start(run_id)

    def pause(self, run_id: int) -> None:
        self._paused.add(run_id)
        self.notify(run_id)
        emit_event(run_id, "Pause requested: running tasks will finish, no new tasks start")

    def cancel(self, run_id: int) -> None:
        self._cancelled.add(run_id)
        self.notify(run_id)

    def wake(self, run_id: int) -> None:
        """An approval was decided: nudge a live run, or restart one whose worker went away."""
        if self.is_active(run_id):
            self.notify(run_id)
            return
        with session_scope() as s:
            run = s.get(Run, run_id)
            live = run is not None and run.status in ("waiting", "running", "interrupted")
        if live:
            self.start(run_id)

    def notify(self, run_id: int) -> None:
        if event := self._wake.get(run_id):
            event.set()

    async def shutdown(self) -> None:
        owned = [rid for rid, t in self._tasks.items() if not t.done()]
        live = [t for t in self._tasks.values() if not t.done()]
        for task in live:
            task.cancel()
        if live:
            await asyncio.gather(*live, return_exceptions=True)
        for run_id in owned:  # graceful hand-over: another worker can adopt immediately
            leases.release(run_id)
        self._tasks.clear()
        self._wake.clear()

    # ------------------------------------------------------------------ scheduler loop

    async def _loop(self, run_id: int) -> None:
        running: dict[str, asyncio.Task[None]] = {}
        try:
            ctx = self._context(run_id)
            emit_event(run_id, f"Run started with harness '{ctx['harness_id']}', max {ctx['max_parallel']} parallel, "
                               f"sandbox '{ctx['sandbox']}'")
            while True:
                if run_id in self._cancelled:
                    for task in running.values():
                        task.cancel()
                    await asyncio.gather(*running.values(), return_exceptions=True)
                    self._finish(run_id, "cancelled", "Cancelled by user")
                    return
                nodes = self._nodes(run_id)
                self._apply_approvals(run_id, nodes)
                self._release_held(run_id, ctx["product_dir"])
                nodes = self._nodes(run_id)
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
                    chosen = scheduler.pick(nodes, set(running), ctx["owns"], ctx["max_parallel"], globs_overlap)
                    by_key = {n.key: n for n in nodes}
                    for key in chosen.wait:
                        node = by_key[key]
                        if node.handler == "approval":
                            self._open_approval(run_id, node, ctx)
                        else:
                            self._open_wait(run_id, node, ctx)
                    for key in chosen.start:
                        node = by_key[key]
                        if not self._claim_node(run_id, key, node.attempts + 1):
                            continue  # another worker started it first
                        running[key] = asyncio.create_task(self._execute(run_id, key, ctx))
                    self._note_held(run_id, chosen.held)

                if paused and not running:
                    self._finish(run_id, "paused", None, final=False)
                    return

                if not leases.renew(run_id):  # another worker took this run over: stop here, it continues there
                    emit_event(run_id, f"Worker {leases.WORKER_ID} lost this run to worker {leases.owner(run_id)}", "warn")
                    for task in running.values():
                        task.cancel()
                    await asyncio.gather(*running.values(), return_exceptions=True)
                    return
                waiting = any(n.status == "waiting" for n in self._nodes(run_id))
                self._set_run(run_id, status="waiting" if (waiting and not running) else "running",
                              heartbeat_at=now())

                wake = self._wake[run_id]
                wake.clear()
                waiters: set[asyncio.Future[Any]] = set(running.values())
                waiters.add(asyncio.ensure_future(wake.wait()))
                _done, pending = await asyncio.wait(waiters, timeout=1.5, return_when=asyncio.FIRST_COMPLETED)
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
            if node is None:  # explicit: asserts vanish under python -O
                raise RuntimeError("internal invariant failed: node is not None")
            n = {c: getattr(node, c) for c in ("key", "title", "role", "lane", "tier", "handler", "check",
                                                 "instructions", "owns", "params", "attempts", "max_attempts")}

        async def emit(level: str, message: str) -> None:
            await asyncio.to_thread(emit_event, run_id, message, level, key)

        with span("task", run_id=run_id, key=key, handler=n["handler"]):
            if n["handler"] == "gate":
                await self._run_gate(run_id, key, n, ctx, emit)
            else:
                await self._run_agent(run_id, key, n, ctx, emit)

    async def _run_gate(self, run_id: int, key: str, n: dict[str, Any], ctx: dict[str, Any], emit) -> None:
        product_dir: Path = ctx["product_dir"]
        await emit("info", f"Gate started: {n['title']}")
        gate_ctx = GateContext(
            product_dir=product_dir, source_dir=ctx["source_dir"],
            params={**(n["params"] or {}), "features": ctx["product"].get("features", []), "intake": ctx["product"]},
            stack=ctx["stack"], guardrails=ctx["guardrails"], org=ctx["org"],
            simulated=ctx["harness_id"] == "simulated", branch=ctx["branch"],
            run_results={x.key: x.status for x in self._nodes(run_id)}, run_id=run_id, tenant=ctx["tenant"],
        )
        try:
            result = await run_gate(n["check"] or "", gate_ctx, emit)
        except Exception as exc:  # gates fail closed
            result = type("R", (), {"ok": False, "summary": f"Gate error: {exc}"})()
        if self._stale(run_id, key):
            return
        if result.ok:
            if n["check"] == "merge":
                self._set_run(run_id, work_ref="main")
            if n["check"] == "requirements_baseline" and ctx["product"].get("door") == "new":
                note = await asyncio.to_thread(self._expand_stories, run_id, ctx)
                if note:
                    await emit("info", note)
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

    def _pick_harness(self, n: dict[str, Any], ctx: dict[str, Any]):
        from .. import providers

        picked = self._pick_harness_unchecked(n, ctx)
        if refusal := providers.check(picked[1], ctx["org"]):  # the harness actually used, before every task
            raise PermissionError(refusal)
        return picked

    def _pick_harness_unchecked(self, n: dict[str, Any], ctx: dict[str, Any]):
        wanted = (n["params"] or {}).get("harness")
        if wanted and wanted != ctx["harness_id"] and ctx["harness_id"] != "simulated":
            try:
                candidate = get_harness(wanted)
                if candidate.available()[0]:
                    return candidate, wanted, None
                note = f"Review harness '{wanted}' not ready; using '{ctx['harness_id']}'"
                return get_harness(ctx["harness_id"]), ctx["harness_id"], note
            except KeyError:
                pass
        return get_harness(ctx["harness_id"]), ctx["harness_id"], None

    async def _run_agent(self, run_id: int, key: str, n: dict[str, Any], ctx: dict[str, Any], emit) -> None:
        """Do -> check -> fix loop (architecture.md §4.7) inside a private worktree (enterprise.md §3)."""
        product_dir: Path = ctx["product_dir"]
        harness, harness_id, note = self._pick_harness(n, ctx)
        if note:
            await emit("warn", note)
        elif harness_id != ctx["harness_id"]:
            await emit("info", f"Independent review by harness '{harness_id}'")
        simulated = harness_id == "simulated"
        base_params = dict(n["params"] or {})
        target = self._work_ref(run_id)
        base_ref = base_params.get("base_ref") or target
        gate_feedback = base_params.get("feedback")
        problems: list[str] = []
        summary = ""
        wt, branch = await asyncio.to_thread(workspace.create_worktree, product_dir, key, base_ref)
        try:
            for loop_no in range(1, TASK_LOOPS + 1):
                if not simulated:
                    estimate = TIER_ESTIMATE_USD.get(n["tier"], 0.8)
                    spent = self._spent(run_id)
                    if spent + estimate > ctx["budget_usd"]:
                        self._set_node(run_id, key, status="failed", finished_at=now(),
                                       summary=f"Budget governor: ${spent:.2f} spent + ~${estimate:.2f} > "
                                               f"${ctx['budget_usd']:.2f}")
                        await emit("error", "Budget exceeded; task not started (Article IX)")
                        return
                feedback = "\n\n".join(filter(None, [
                    gate_feedback,
                    (f"Your previous attempt (loop {loop_no - 1}/{TASK_LOOPS}) did not pass its acceptance checks:\n"
                     + "\n".join(f"- {p}" for p in problems)) if problems else None,
                ]))
                params = {**base_params, "feedback": feedback or None}
                pinned = ((ctx["org"].get("models") or {}).get("pinned") or {})
                if pinned.get(n["tier"]):  # reproducibility: an exact model version per tier from the Org Profile
                    params["model_pin"] = pinned[n["tier"]]
                tier = effective_tier(n["tier"], base_params.get("playbook"), self._spent(run_id), ctx["budget_usd"],
                                      ctx["org"])
                if tier != n["tier"] and loop_no == 1:
                    await emit("warn", f"Budget routing: {n['tier']} → {tier} (over the Org Profile threshold)")
                envelope = TaskEnvelope(
                    node_key=key, title=n["title"], role=n["role"], lane=n["lane"], tier=tier,
                    instructions=n["instructions"], owns=n["owns"] or [], product=ctx["product"],
                    stack=ctx["stack"], guardrails=ctx["guardrails"], org=ctx["org"], params=params,
                    extra_dirs=[ctx["source_dir"]] if ctx["source_dir"] else [],
                    **_deploy_scope({**params, "_node_key": key}, {**ctx, "run_id": run_id}), tenant=ctx["tenant"],
                )
                if loop_no > 1:
                    await emit("warn", f"Task loop {loop_no}/{TASK_LOOPS}: fixing {len(problems)} problem(s)")
                from .. import promptlog
                from ..harness import render_prompt

                prompt_text = render_prompt(envelope)
                model = params.get("model_pin") or promptlog.model_of(harness, tier)
                try:
                    result = await harness.run(envelope, wt, emit)
                except Exception as exc:
                    await emit("error", f"Harness error: {exc}")
                    self._fail_or_retry(run_id, key, f"Harness error: {exc}")
                    return
                digest = await asyncio.to_thread(promptlog.record, ctx["tenant"], run_id, key, loop_no, harness_id,
                                                 model, prompt_text, result.summary)
                self._merge_params(run_id, key, {"prompt_sha256": digest, "model": model or harness_id,
                                                 "harness_used": harness_id})
                self._charge(run_id, key, result.cost_usd, n["tier"], simulated)
                if self._stale(run_id, key):
                    await emit("debug", "Result discarded: this task was reset by a fix loop while it ran")
                    return
                summary = result.summary
                signin_problem = signin_error(result.summary) if not result.ok else None
                if signin_problem:  # retrying cannot fix a bad key or an expired login: stop at once and say how
                    self._set_node(run_id, key, status="failed", finished_at=now(), attempts=999,
                                   summary=f"{signin_problem}\n\nAgent said: {result.summary[:500]}")
                    await emit("error", signin_problem)
                    return
                if not result.ok:
                    problems = [f"The agent reported a failure: {result.summary[:1500]}"]
                else:
                    problems = await verify_task(wt, n["owns"] or [], base_params, ctx["stack"], n["lane"],
                                                 simulated)
                self._record_loops(run_id, key, loop_no)
                if problems and loop_no == 1 and base_params.get("playbook") and not gate_feedback:
                    await asyncio.to_thread(governance.raise_lesson, run_id, "task_loop",
                                            f"task:{base_params['playbook']}", n["title"].split(" · ")[-1],
                                            [base_params["playbook"]], "\n".join(problems))
                if problems:
                    for p in problems[:5]:
                        await emit("warn", f"Check failed: {p[:400]}")
                    continue
                merged, dropped, conflicts = await workspace.finish_task(
                    product_dir, wt, branch, target, n["owns"] or [], f"feat({n['lane']}): {n['title']}"[:200])
                if dropped:
                    await emit("warn", f"Dropped {len(dropped)} change(s) outside owned paths: {', '.join(dropped[:5])}")
                if conflicts:
                    problems = [f"Your work conflicted with work merged meanwhile in: {', '.join(conflicts[:10])}. "
                                "You now have a fresh copy of the latest version; redo your change on top of it."]
                    await emit("warn", problems[0])
                    await asyncio.to_thread(workspace.remove_worktree, product_dir, wt, branch)
                    wt, branch = await asyncio.to_thread(workspace.create_worktree, product_dir, key, target)
                    continue
                from .. import evidence as ev

                proof = await asyncio.to_thread(ev.record, wt, n["owns"] or [], base_params.get("reads") or [],
                                                await asyncio.to_thread(workspace.head, product_dir, target))
                self._merge_params(run_id, key, {"evidence": proof})
                self._set_node(run_id, key, status="passed", finished_at=now(),
                               summary=(f"Passed its checks on loop {loop_no}/{TASK_LOOPS}.\n" + summary)[:4000])
                await emit("info", f"Done on loop {loop_no}/{TASK_LOOPS}{' (merged)' if merged else ''}: {n['title']}")
                return
            detail = "\n".join(f"- {p[:600]}" for p in problems)
            self._set_node(run_id, key, status="failed", finished_at=now(), attempts=999,
                           summary=f"Still failing after {TASK_LOOPS} task loops:\n{detail}")
            await emit("error", f"Task loop exhausted after {TASK_LOOPS} attempts; the run stops here")
        finally:
            await asyncio.to_thread(workspace.remove_worktree, product_dir, wt, branch)

    # ------------------------------------------------------------------ loops

    def _stale(self, run_id: int, key: str) -> bool:
        """True when a fix loop reset this node while it was running; its result must be discarded."""
        return self._nodes_status(run_id, key) != "running"

    def _start_fix_loop(self, run_id: int, origin_key: str, failure: str, who: str | None = None) -> str | None:
        """Record a lesson for what went wrong (governance.md §4), then run the converge loop."""
        self._lesson_from(run_id, origin_key, failure, "review" if who else "gate")
        return self._converge(run_id, origin_key, failure, who)

    def _lesson_from(self, run_id: int, origin_key: str, text: str, source: str) -> None:
        with session_scope() as s:
            nodes = {n.key: n for n in s.scalars(select(Node).where(Node.run_id == run_id))}
            origin = nodes.get(origin_key)
            if origin is None:
                return
            targets = [t for t in (origin.params or {}).get("fix_targets", []) if t in nodes]
            playbooks = [(nodes[t].params or {}).get("playbook") for t in targets]
            name = origin.check or ".".join(origin_key.split(".")[:2])  # a.promote.prod -> a.promote
            title = origin.title
        governance.raise_lesson(run_id, source, f"{source}:{name}", title, playbooks, text)

    def _converge(self, run_id: int, origin_key: str, failure: str, who: str | None = None) -> str | None:
        """Converge loop (architecture.md §4.6). Also used when a reviewer requests changes (enterprise.md §6)."""
        with session_scope() as s:
            nodes = {n.key: n for n in s.scalars(select(Node).where(Node.run_id == run_id))}
            origin = nodes[origin_key]
            params = dict(origin.params or {})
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
            reset.add(origin_key)
            source = f"reviewer {who} requested changes" if who else f"gate '{origin.title}' failed"
            feedback = f"Loop {loop_no}/{limit} — {source}:\n{failure[:3000]}"
            held = 0
            for key in reset:
                node = nodes[key]
                p = dict(node.params or {})
                inputs = ((p.get("evidence") or {}).get("inputs")) or {}
                if (key not in targets and key != origin_key and node.handler == "agent" and node.status == "passed"
                        and inputs):
                    # Held, not reset: once the fixed tasks finish, it re-runs only if a file it reads changed.
                    p["held_for"] = sorted(set(p.get("held_for") or []) | set(targets))
                    node.params = p
                    node.status = "held"
                    held += 1
                    continue
                node.status = "pending"
                node.attempts = 0
                node.finished_at = None
                if key in targets:
                    p["feedback"] = feedback
                    node.summary = f"Sent back by {'review' if who else 'fix'} loop {loop_no}/{limit}"
                if node.handler == "approval":
                    p["round"] = int(p.get("round", 1)) + 1
                node.params = p
            origin.params = {**(origin.params or {}), "loops_used": loop_no}
            origin.summary = f"{'Changes requested' if who else 'Fix loop'} {loop_no}/{limit}: {failure[:500]}"
        kind = "Review loop" if who else "Fix loop"
        return (f"{kind} {loop_no}/{limit}: sending {'the reviewer comments' if who else 'the failure'} back to "
                f"{len(targets)} task(s) ({', '.join(sorted(targets)[:6])}); {len(reset) - held} task(s) will re-run, "
                f"{held} finished task(s) re-run only if a file they read changes")

    def _release_held(self, run_id: int, product_dir: Path) -> None:
        """Decide held tasks once what they wait for has finished: inputs changed → re-run, otherwise keep."""
        from .. import evidence

        notes: list[tuple[str, str, str]] = []
        with session_scope() as s:
            nodes = {n.key: n for n in s.scalars(select(Node).where(Node.run_id == run_id))}
            held = sorted((n for n in nodes.values() if n.status == "held"), key=lambda n: (n.wave, n.key))
            if not held:
                return
            children: dict[str, list[str]] = {}
            for node in nodes.values():
                for dep in node.depends_on or []:
                    children.setdefault(dep, []).append(node.key)
            for node in held:
                wait = [k for k in (node.params or {}).get("held_for") or [] if k in nodes]
                if any(nodes[k].status not in TERMINAL for k in wait):
                    continue
                p = dict(node.params or {})
                p.pop("held_for", None)
                changed = evidence.drift(product_dir, ((p.get("evidence") or {}).get("inputs")) or {})
                if changed:
                    node.status, node.attempts, node.finished_at = "pending", 0, None
                    p["feedback"] = ("Files this task reads changed in a fix loop: " + ", ".join(changed[:10])
                                     + ". Update your output to match them; keep everything that is still right.")
                    frontier = list(children.get(node.key, []))
                    while frontier:  # held descendants now also wait for this re-run
                        d = nodes[frontier.pop()]
                        if d.status == "held":
                            d.params = {**(d.params or {}),
                                        "held_for": sorted(set((d.params or {}).get("held_for") or []) | {node.key})}
                        frontier += children.get(d.key, [])
                    notes.append((node.key, "info", f"Inputs changed ({', '.join(changed[:5])}): re-running"))
                else:
                    node.status = "passed"
                    notes.append((node.key, "info", "Inputs unchanged after the fix loop: result kept (no re-run)"))
                node.params = p
        for key, level, message in notes:
            emit_event(run_id, message, level, key)

    def _fail_or_retry(self, run_id: int, key: str, summary: str) -> None:
        with session_scope() as s:
            node = s.scalar(select(Node).where(Node.run_id == run_id, Node.key == key))
            if node is None:  # explicit: asserts vanish under python -O
                raise RuntimeError("internal invariant failed: node is not None")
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

    # ------------------------------------------------------------------ approvals (reviews over time)

    @staticmethod
    def _round(node: Node) -> int:
        return int((node.params or {}).get("round", 1))

    def _evidence(self, run_id: int, ctx: dict[str, Any]) -> dict[str, Any]:
        product_dir: Path = ctx["product_dir"]
        ref = self._work_ref(run_id)
        with session_scope() as s:
            previous = [a.evidence for a in s.scalars(
                select(Approval).where(Approval.run_id == run_id, Approval.status == "approved").order_by(Approval.id)
            ) if a.evidence]
        base = previous[-1].get("head") if previous else None
        files = workspace.diff_stat(product_dir, base, ref)
        statuses = {n.key: n.status for n in self._nodes(run_id) if n.handler == "gate"}
        return {
            "base": base, "head": workspace.head(product_dir, ref), "files": files[:300],
            "spec_files": [f["file"] for f in files if f["file"].startswith("docs/spec/")],
            "gates": statuses, "spent_usd": round(self._spent(run_id), 4),
        }

    def _open_approval(self, run_id: int, node: Node, ctx: dict[str, Any]) -> None:
        if not node.required:
            self._set_node(run_id, node.key, status="passed", finished_at=now(),
                           summary="Auto-approved: not required at this autonomy level / Org Profile")
            emit_event(run_id, f"Auto-approved: {node.title}", node_key=node.key)
            return
        rnd = self._round(node)
        evidence = self._evidence(run_id, ctx)
        if guide := (node.params or {}).get("review_guide"):
            evidence["review_guide"] = guide  # what the human should check (packs/review-guides)
        with session_scope() as s:
            existing = s.scalar(select(Approval).where(Approval.run_id == run_id, Approval.node_key == node.key,
                                                       Approval.round == rnd))
            if existing is None:
                existing = Approval(run_id=run_id, node_key=node.key, title=node.title, round=rnd, evidence=evidence,
                                    approver_role=node.approver or "approver")
                s.add(existing)
                s.flush()
            approval_id = existing.id
        self._set_node(run_id, node.key, status="waiting")
        emit_event(run_id, f"Waiting for approval ({node.approver}, round {rnd}): {node.title}", "warn", node.key)
        notify("approval", f"Approval needed ({node.approver}): {node.title} — {ctx['product']['name']}", run_id)
        from .. import integrations

        integrations.emit("approval.needed", {"run_id": run_id, "approval": approval_id, "node": node.key,
                                              "title": node.title,
                                              "approver_role": node.approver, "round": rnd,
                                              "product": ctx["product"]["name"]}, ctx["tenant"])

    def _apply_approvals(self, run_id: int, nodes: list[Node]) -> None:
        waiting = {n.key: n for n in nodes if n.status == "waiting"}
        if not waiting:
            return
        decisions: list[tuple[str, Approval]] = []
        with session_scope() as s:
            for key, node in waiting.items():
                appr = s.scalar(select(Approval).where(Approval.run_id == run_id, Approval.node_key == key,
                                                       Approval.round == self._round(node)))
                if appr is not None and appr.status != "pending":
                    s.expunge(appr)
                    decisions.append((key, appr))
        for key, appr in decisions:
            who = appr.decided_by or "a reviewer"
            if appr.status == "approved":
                self._set_node(run_id, key, status="passed", finished_at=now(),
                               summary=f"Approved by {who}{': ' + appr.comment if appr.comment else ''}")
            elif appr.status == "changes_requested":
                message = self._start_fix_loop(run_id, key, appr.comment or "(no comment)", who=who)
                if message:
                    emit_event(run_id, message, "warn", key)
                else:
                    self._set_node(run_id, key, status="failed", finished_at=now(),
                                   summary=f"Changes requested by {who}, but no review loops left: {appr.comment}")
            else:
                self._lesson_from(run_id, key, appr.comment or "Rejected", "review")
                self._set_node(run_id, key, status="failed", finished_at=now(),
                               summary=f"Rejected by {who}{': ' + appr.comment if appr.comment else ''}")

    def _propagate_skips(self, run_id: int, nodes: list[Node]) -> None:
        status = {n.key: n.status for n in nodes}
        changed = True
        while changed:
            changed = False
            for n in nodes:
                if status[n.key] == "pending" and scheduler.blocked_by_failure(n, status):
                    status[n.key] = "skipped"
                    n.status = "skipped"
                    changed = True
                    self._set_node(run_id, n.key, status="skipped", summary="Skipped: an upstream task failed")

    def _expand_stories(self, run_id: int, ctx: dict[str, Any]) -> str | None:
        """Frozen PRD -> one build task per story and lane (stories.py). Falls back to feature groups if unparsable."""
        from .. import stories

        prd = stories.load(Path(ctx["product_dir"]))
        if prd is None or not prd.stories:
            return "Story breakdown skipped: no stories found in the PRD; building by feature group"
        if len(prd.stories) > stories.MAX_STORIES:
            return f"Story breakdown skipped: {len(prd.stories)} stories (limit {stories.MAX_STORIES}); feature groups"
        with session_scope() as s:
            rows = list(s.scalars(select(Node).where(Node.run_id == run_id)))
            builds = [r for r in rows if r.handler == "agent" and r.status == "pending"
                      and (r.params or {}).get("playbook") == "build" and not (r.params or {}).get("story")]
            if not builds:
                return None
            fields = ("key", "title", "wave", "lane", "role", "handler", "tier", "check", "approver", "required",
                      "depends_on", "owns", "instructions", "params", "max_attempts")
            dicts = [{f: getattr(r, f) for f in fields} for r in builds]
            lanes = ["backend", *sorted({d["lane"] for d in dicts} - {"backend"})]
            new, mapping = stories.expansion(prd, dicts, lanes)
            for r in builds:
                s.delete(r)
            s.flush()
            for d in new:
                s.add(Node(run_id=run_id, **{k: v for k, v in d.items() if k in fields}, status="pending",
                           attempts=0))
            for r in rows:
                if r in builds:
                    continue
                r.depends_on = stories.rewrite_refs(list(r.depends_on or []), mapping)
                r.params = stories.rewrite_refs(dict(r.params or {}), mapping)
        ctx["owns"].update({d["key"]: list(d["owns"] or []) for d in new})  # same-lane stories never overlap
        missing = [x.id for x in prd.stories if not x.criteria.strip()]
        note = (f"Story breakdown: {len(prd.stories)} stories x {len(lanes)} lane(s) = {len(new)} build tasks, "
                "each with its acceptance criteria verbatim")
        return note + (f"; stories without criteria: {', '.join(missing)}" if missing else "")

    def _open_wait(self, run_id: int, node: Node, ctx: dict[str, Any]) -> None:
        """A wait node (external dependency, review window): waits without a parallel slot until resolved."""
        from .. import waits

        outcome = waits.check(run_id, node, ctx)
        if outcome is None:
            if node.status != "waiting":
                self._set_node(run_id, node.key, status="waiting")
                emit_event(run_id, f"Waiting: {node.title}", "warn", node.key)
            return
        ok, summary = outcome
        self._set_node(run_id, node.key, status="passed" if ok else "failed", finished_at=now(), summary=summary)
        emit_event(run_id, f"{'Resolved' if ok else 'Failed'}: {node.title} — {summary}", "info" if ok else "error",
                   node.key)

    def _note_held(self, run_id: int, held: dict[str, str]) -> None:
        """Say once why a ready task is not starting (lock, file overlap, parallel limit)."""
        seen = self._held.setdefault(run_id, {})
        for key, why in held.items():
            if seen.get(key) != why and why != "parallel limit reached":
                emit_event(run_id, f"Ready but held: {why}", "info", key)
            seen[key] = why

    @staticmethod
    def _claim_node(run_id: int, key: str, attempt: int) -> bool:
        """Atomic pending -> running (compare-and-set): only one worker can start a task."""
        from sqlalchemy import update

        with session_scope() as s:
            result = s.execute(update(Node).where(Node.run_id == run_id, Node.key == key, Node.status == "pending")
                               .values(status="running", started_at=now(), attempts=attempt))
            return bool(getattr(result, "rowcount", 0))

    # ------------------------------------------------------------------ persistence helpers

    def _context(self, run_id: int) -> dict[str, Any]:
        from ..sandbox import get_sandbox

        with session_scope() as s:
            run = s.get(Run, run_id)
            if run is None:  # explicit: asserts vanish under python -O
                raise RuntimeError("internal invariant failed: run is not None")
            project = s.get(Project, run.project_id)
            if project is None:  # explicit: asserts vanish under python -O
                raise RuntimeError("internal invariant failed: project is not None")
            nodes = list(s.scalars(select(Node).where(Node.run_id == run_id)))
            intake = dict(project.intake or {})
            return {
                "harness_id": run.harness,
                "tenant": project.tenant or "default",
                "max_parallel": run.max_parallel,
                "budget_usd": run.budget_usd,
                "branch": run.branch,
                "sandbox": get_sandbox().mode,
                "product_dir": Path(project.workspace_path),
                "source_dir": Path(intake["_source_dir"]) if intake.get("_source_dir") else None,
                "product": {"name": project.name, "door": project.door, **intake},
                "stack": packs.get_stack(project.stack),
                "guardrails": packs.get_guardrails(project.guardrails),
                "org": packs.get_org_profile(project.org_profile),
                "owns": {n.key: list(n.owns or []) for n in nodes},
            }

    @staticmethod
    def _work_ref(run_id: int) -> str:
        with session_scope() as s:
            run = s.get(Run, run_id)
            return (run.work_ref or run.branch or "main") if run else "main"

    @staticmethod
    def _nodes(run_id: int) -> list[Node]:
        with session_scope() as s:
            return list(s.scalars(select(Node).where(Node.run_id == run_id)))

    @staticmethod
    def _nodes_status(run_id: int, key: str) -> str:
        with session_scope() as s:
            return s.scalar(select(Node.status).where(Node.run_id == run_id, Node.key == key)) or "pending"

    @staticmethod
    def _merge_params(run_id: int, key: str, extra: dict[str, Any]) -> None:
        with session_scope() as s:
            node = s.scalar(select(Node).where(Node.run_id == run_id, Node.key == key))
            if node is not None:
                node.params = {**(node.params or {}), **extra}

    @staticmethod
    def _set_node(run_id: int, key: str, **fields: Any) -> None:
        with session_scope() as s:
            node = s.scalar(select(Node).where(Node.run_id == run_id, Node.key == key))
            if node is None:  # explicit: asserts vanish under python -O
                raise RuntimeError("internal invariant failed: node is not None")
            for name, value in fields.items():
                setattr(node, name, value)

    @staticmethod
    def _set_run(run_id: int, **fields: Any) -> None:
        with session_scope() as s:
            run = s.get(Run, run_id)
            if run is None:  # explicit: asserts vanish under python -O
                raise RuntimeError("internal invariant failed: run is not None")
            for name, value in fields.items():
                setattr(run, name, value)

    @staticmethod
    def _record_loops(run_id: int, key: str, loop_no: int) -> None:
        with session_scope() as s:
            node = s.scalar(select(Node).where(Node.run_id == run_id, Node.key == key))
            if node is not None:
                node.params = {**(node.params or {}), "task_loops_used": loop_no}

    @staticmethod
    def _spent(run_id: int) -> float:
        with session_scope() as s:
            run = s.get(Run, run_id)
            return float(run.spent_usd) if run else 0.0

    @staticmethod
    def _charge(run_id: int, key: str, cost: float, tier: str, simulated: bool) -> None:
        """Record cost; when a real harness reports none, charge the tier estimate and flag the run."""
        estimated = False
        if not cost and not simulated:
            cost = TIER_ESTIMATE_USD.get(tier, 0.8)
            estimated = True
        if not cost:
            return
        with session_scope() as s:
            run = s.get(Run, run_id)
            node = s.scalar(select(Node).where(Node.run_id == run_id, Node.key == key))
            if run:
                run.spent_usd = float(run.spent_usd) + cost
                if estimated:
                    run.cost_estimated = True
            if node:
                node.cost_usd = float(node.cost_usd) + cost

    def _finish(self, run_id: int, status: str, error: str | None, final: bool = True) -> None:
        self._set_run(run_id, status=status, error=error, finished_at=now() if final else None, heartbeat_at=now())
        leases.release(run_id)
        messages = {"passed": "Run completed successfully", "failed": f"Run failed. {error or ''}",
                    "cancelled": "Run cancelled", "paused": "Run paused"}
        emit_event(run_id, messages.get(status, status), "error" if status == "failed" else "info")
        if status in ("passed", "failed"):
            notify(f"run_{status}", messages[status], run_id)
            from .. import integrations, tenancy

            integrations.emit(f"run.{status}", {"run_id": run_id, "error": error},
                              tenancy.run_tenant(run_id) or "default")
        if final and status in ("passed", "failed", "cancelled"):
            governance.on_run_finished(run_id, status)
        if final and status in ("passed", "failed"):
            self._retro(run_id)

    @staticmethod
    def _retro(run_id: int) -> None:
        """Retro protocol (metrics.py): write the retro, escalate what crossed a limit. Never breaks a run."""
        try:
            from .. import evolution, metrics

            path, rules = metrics.retro(run_id)
            if path is not None:
                emit_event(run_id, f"Retro written: {path.name}" + (f" — {len(rules)} escalation(s)" if rules else ""))
            for rule in rules:
                evolution.raise_proposal(run_id, rule)
        except Exception:  # pragma: no cover - measurement must never fail a delivery
            log.exception("retro failed for run %s", run_id)


manager = RunManager()
