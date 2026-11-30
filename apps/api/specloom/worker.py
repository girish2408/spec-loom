"""Execution-plane worker (enterprise.md §3).

Claims commands written by the API, runs the scheduler and resumes live runs after a restart.
Run it with `python -m specloom.worker`, or embedded in the API for development (SPECLOOM_EMBEDDED_WORKER=1).
"""

from __future__ import annotations

import asyncio
import logging
import os
import signal
from datetime import UTC, datetime, timedelta

from sqlalchemy import or_, select, update

from . import leases
from .db import init_engine, session_scope
from .models import Run, RunCommand, WorkerStatus
from .runner import emit_event, manager

log = logging.getLogger("specloom.worker")
HEARTBEAT_STALE_S = 30


def _housekeeping() -> None:
    """SIEM delivery and retention (siem.py, promptlog.py). Never raises into the worker loop."""
    from . import promptlog, siem

    for job in (siem.push_pending, siem.retention, promptlog.purge):
        try:
            job()
        except Exception:  # noqa: BLE001 - logged; retried next minute
            log.exception("housekeeping job %s failed", job.__name__)


def enqueue(run_id: int, action: str, actor: str) -> None:
    with session_scope() as s:
        s.add(RunCommand(run_id=run_id, action=action, created_by=actor))


def is_active(run: Run) -> bool:
    if run.status not in ("running", "waiting"):
        return False
    if run.heartbeat_at is None:
        return False
    beat = run.heartbeat_at if run.heartbeat_at.tzinfo else run.heartbeat_at.replace(tzinfo=UTC)
    return datetime.now(UTC) - beat < timedelta(seconds=HEARTBEAT_STALE_S)


def _claim(limit: int = 20) -> list[tuple[int, int, str]]:
    """Commands for runs this worker owns, or that nobody owns (yet). Safe with several workers."""
    at = datetime.now(UTC)
    with session_scope() as s:
        q = (select(RunCommand.id, RunCommand.run_id, RunCommand.action).join(Run, Run.id == RunCommand.run_id)
             .where(RunCommand.claimed_at.is_(None),
                    or_(Run.lease_owner.is_(None), Run.lease_owner == leases.WORKER_ID, Run.lease_until.is_(None),
                        Run.lease_until < at))
             .order_by(RunCommand.id).limit(limit))
        candidates = list(s.execute(q))
    claimed: list[tuple[int, int, str]] = []
    for command_id, run_id, action in candidates:
        with session_scope() as s:  # compare-and-set: only one worker wins each command
            result = s.execute(update(RunCommand).where(RunCommand.id == command_id, RunCommand.claimed_at.is_(None))
                               .values(claimed_at=datetime.now(UTC)))
        if (getattr(result, "rowcount", 0) or 0) == 1:
            claimed.append((command_id, run_id, action))
    return claimed


def _record_error(command_id: int, error: str) -> None:
    with session_scope() as s:
        row = s.get(RunCommand, command_id)
        if row:
            row.error = error[:2000]


def _dispatch(run_id: int, action: str) -> None:
    if action == "start":
        manager.start(run_id)
    elif action == "resume":
        manager.resume(run_id)
    elif action == "pause":
        manager.pause(run_id)
    elif action == "wake":
        manager.wake(run_id)
    elif action == "cancel":
        if manager.is_active(run_id):
            manager.cancel(run_id)
        else:
            with session_scope() as s:
                run = s.get(Run, run_id)
                if run:
                    run.status = "cancelled"
            emit_event(run_id, "Run cancelled")
    else:
        raise ValueError(f"Unknown command {action}")


def _engine_kind() -> str:
    """isolated = SpecLoom's own sandbox engine (compose); host = this machine's Docker (pip install); none."""
    host = os.environ.get("DOCKER_HOST", "")
    if host.startswith("tcp://"):
        return "isolated"
    return "host" if os.environ.get("SPECLOOM_SANDBOX") == "docker" else "none"


def local_capabilities() -> dict:
    from . import __version__, packs, secrets_store
    from .harness import list_harnesses
    from .sandbox import get_sandbox, image_status

    sandbox = get_sandbox()
    stored = secrets_store.load_into_env()  # keys typed into the portal become usable within seconds
    return {
        "version": __version__,
        "sandbox": {"mode": sandbox.mode, "secure": sandbox.secure, "image": sandbox.image,
                    "runtime": sandbox.runtime or "runc", "engine": _engine_kind(),
                    "image_status": image_status.get(sandbox.image, "unknown" if sandbox.secure else "n/a")},
        "harnesses": list_harnesses(),
        "clouds": [packs.cloud_readiness(c) for c in packs.list_clouds()],
        "webhook": bool(os.environ.get("SPECLOOM_WEBHOOK_URL")),
        "secret_public_key": secrets_store.public_key_b64(),
        "stored_keys": stored,
    }


def publish_status() -> None:
    data = {**local_capabilities(), "worker_id": leases.WORKER_ID, "active_runs": len(manager.active_runs())}
    with session_scope() as s:
        row = s.scalar(select(WorkerStatus).where(WorkerStatus.name == leases.WORKER_ID))
        if row is None:
            row = WorkerStatus(name=leases.WORKER_ID)
            s.add(row)
        row.data = data
        row.updated_at = datetime.now(UTC)


def capabilities(embedded: bool) -> dict:
    """For the API: the embedded worker's capabilities, or what the separate worker last published."""
    if embedded:
        return {**local_capabilities(), "worker_online": True}
    with session_scope() as s:
        rows = list(s.scalars(select(WorkerStatus).order_by(WorkerStatus.updated_at.desc())))
    if not rows:
        return {"worker_online": False, "workers_online": 0, "harnesses": [], "clouds": [],
                "sandbox": {"mode": "unknown", "secure": False}}

    def fresh(row: WorkerStatus) -> bool:
        beat = row.updated_at if row.updated_at.tzinfo else row.updated_at.replace(tzinfo=UTC)
        return datetime.now(UTC) - beat < timedelta(seconds=60)

    online = [r for r in rows if fresh(r)]
    latest = online[0] if online else rows[0]
    return {**(latest.data or {}), "worker_online": bool(online), "workers_online": len(online),
            "workers": [{"id": r.name, "active_runs": (r.data or {}).get("active_runs", 0)} for r in online]}


def _single_worker_db() -> bool:
    from .config import get_settings

    return get_settings().database_url.startswith("sqlite")


def adopt_orphans(startup: bool = False) -> list[int]:
    """Durable execution: live runs whose worker stopped renewing its lease continue on this worker.

    With SQLite only one worker can exist, so at start-up it takes back its runs immediately instead of waiting for
    the old lease to expire.
    """
    if startup and _single_worker_db():
        with session_scope() as s:
            ids = [r.id for r in s.scalars(select(Run).where(Run.status.in_(leases.LIVE)))]
        force = True
    else:
        ids, force = leases.orphans(), False
    adopted = []
    for run_id in ids:
        if manager.is_active(run_id):
            continue
        previous = leases.owner(run_id)
        if manager.start(run_id, force=force):
            note = "Worker restarted" if previous in (None, leases.WORKER_ID) else f"Worker {previous} stopped"
            emit_event(run_id, f"{note}: worker {leases.WORKER_ID} resumed this run", "warn")
            adopted.append(run_id)
    return adopted


resume_live_runs = adopt_orphans  # earlier name


async def run_worker(stop: asyncio.Event, poll_s: float = 0.4) -> None:
    from .sandbox import ensure_image, get_sandbox

    sandbox = get_sandbox()
    prepare = asyncio.create_task(ensure_image(sandbox.image)) if sandbox.mode == "docker" else None
    resumed = adopt_orphans(startup=True)
    if resumed:
        log.info("resumed runs %s", resumed)
    last_status = 0.0
    from . import plugins

    plugins.load()
    evolve_every = float(os.environ.get("SPECLOOM_EVOLUTION_HOURS", "24")) * 3600
    last_evolve = asyncio.get_running_loop().time() - evolve_every + 120  # first scan two minutes after start
    last_outbox = 0.0
    last_siem = 0.0
    while not stop.is_set():
        now_s = asyncio.get_running_loop().time()
        if now_s - last_status > 10:
            await asyncio.to_thread(publish_status)
            adopted = adopt_orphans()
            if adopted:
                log.info("adopted runs %s from stopped workers", adopted)
            last_status = now_s
        if now_s - last_outbox > 5:  # webhooks and tool sync (integrations.py), at least once
            last_outbox = now_s
            from . import integrations

            asyncio.get_running_loop().run_in_executor(None, integrations.deliver_pending)
        if now_s - last_siem > 60:  # audit -> SIEM, then retention (daily-ish; cheap when nothing is due)
            last_siem = now_s
            asyncio.get_running_loop().run_in_executor(None, _housekeeping)
        if evolve_every > 0 and now_s - last_evolve > evolve_every:
            last_evolve = now_s
            from . import evolution  # framework proposals from lessons, gates and review dates (evolution.md)

            asyncio.get_running_loop().run_in_executor(None, evolution.scan_all)
        for command_id, run_id, action in await asyncio.to_thread(_claim):
            try:
                _dispatch(run_id, action)
            except Exception as exc:  # keep the worker alive
                log.exception("command %s failed", command_id)
                await asyncio.to_thread(_record_error, command_id, str(exc))
        try:
            await asyncio.wait_for(stop.wait(), timeout=poll_s)
        except TimeoutError:
            pass
    if prepare is not None and not prepare.done():
        prepare.cancel()
    await manager.shutdown()


def main() -> None:  # pragma: no cover - process entrypoint
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s %(message)s")
    init_engine()
    from .sandbox import get_sandbox

    log.info("SpecLoom worker started (sandbox=%s, parallel=%s)", get_sandbox().mode,
             os.environ.get("SPECLOOM_MAX_PARALLEL", "4"))

    async def runner() -> None:
        stop = asyncio.Event()
        loop = asyncio.get_running_loop()
        for sig in (signal.SIGINT, signal.SIGTERM):
            loop.add_signal_handler(sig, stop.set)
        await run_worker(stop)

    asyncio.run(runner())


if __name__ == "__main__":  # pragma: no cover
    main()
