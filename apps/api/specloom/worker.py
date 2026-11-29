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

from sqlalchemy import select

from .db import init_engine, session_scope
from .models import Run, RunCommand, WorkerStatus
from .runner import emit_event, manager

log = logging.getLogger("specloom.worker")
HEARTBEAT_STALE_S = 30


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
    with session_scope() as s:
        rows = list(s.scalars(select(RunCommand).where(RunCommand.claimed_at.is_(None))
                              .order_by(RunCommand.id).limit(limit)))
        for row in rows:
            row.claimed_at = datetime.now(UTC)
        return [(r.id, r.run_id, r.action) for r in rows]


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
    with session_scope() as s:
        row = s.get(WorkerStatus, 1)
        if row is None:
            row = WorkerStatus(id=1)
            s.add(row)
        row.data = local_capabilities()
        row.updated_at = datetime.now(UTC)


def capabilities(embedded: bool) -> dict:
    """For the API: the embedded worker's capabilities, or what the separate worker last published."""
    if embedded:
        return {**local_capabilities(), "worker_online": True}
    with session_scope() as s:
        row = s.get(WorkerStatus, 1)
        if row is None:
            return {"worker_online": False, "harnesses": [], "clouds": [], "sandbox": {"mode": "unknown", "secure": False}}
        beat = row.updated_at if row.updated_at.tzinfo else row.updated_at.replace(tzinfo=UTC)
        online = datetime.now(UTC) - beat < timedelta(seconds=60)
        return {**(row.data or {}), "worker_online": online}


def resume_live_runs() -> list[int]:
    """Durable execution: runs that were live when the previous worker stopped continue automatically."""
    with session_scope() as s:
        ids = [r.id for r in s.scalars(select(Run).where(Run.status.in_(("running", "waiting"))))]
    for run_id in ids:
        if not manager.is_active(run_id):
            emit_event(run_id, "Worker restarted: resuming this run", "warn")
            manager.start(run_id)
    return ids


async def run_worker(stop: asyncio.Event, poll_s: float = 0.4) -> None:
    from .sandbox import ensure_image, get_sandbox

    sandbox = get_sandbox()
    prepare = asyncio.create_task(ensure_image(sandbox.image)) if sandbox.mode == "docker" else None
    resumed = resume_live_runs()
    if resumed:
        log.info("resumed runs %s", resumed)
    last_status = 0.0
    while not stop.is_set():
        now_s = asyncio.get_running_loop().time()
        if now_s - last_status > 10:
            await asyncio.to_thread(publish_status)
            last_status = now_s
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
