"""Run leases: several workers share the work, and a run moves to another worker when its worker dies.

A worker owns a run while its lease is fresh. The scheduler renews the lease on every tick (≈1.5 s); if a worker
stops renewing (crash, network split, machine off), the lease expires after SPECLOOM_LEASE_S and any other worker
adopts the run and resumes it from the database. A worker that finds its lease taken stops working on that run, so a
run never executes on two workers at once. Commands for a run are only claimed by the worker that owns it.
"""

from __future__ import annotations

import os
import socket
from datetime import UTC, datetime, timedelta

from sqlalchemy import or_, select, update

from .db import session_scope
from .models import Run

WORKER_ID = os.environ.get("SPECLOOM_WORKER_ID") or f"{socket.gethostname()}-{os.getpid()}"
LEASE_S = int(os.environ.get("SPECLOOM_LEASE_S", "45"))
LIVE = ("running", "waiting")


def now() -> datetime:
    return datetime.now(UTC)


def _free(at: datetime):
    return or_(Run.lease_owner.is_(None), Run.lease_owner == WORKER_ID, Run.lease_until.is_(None), Run.lease_until < at)


def claim(run_id: int, force: bool = False) -> bool:
    """Take (or keep) the lease. `force` is for single-worker databases (SQLite) at start-up."""
    at = now()
    with session_scope() as s:
        cond = [Run.id == run_id] + ([] if force else [_free(at)])
        result = s.execute(update(Run).where(*cond).values(lease_owner=WORKER_ID,
                                                            lease_until=at + timedelta(seconds=LEASE_S)))
        return (getattr(result, "rowcount", 0) or 0) == 1


def renew(run_id: int) -> bool:
    """False means another worker has taken this run over: stop working on it."""
    at = now()
    with session_scope() as s:
        result = s.execute(update(Run).where(Run.id == run_id, Run.lease_owner == WORKER_ID)
                           .values(lease_until=at + timedelta(seconds=LEASE_S)))
        return (getattr(result, "rowcount", 0) or 0) == 1


def release(run_id: int) -> None:
    with session_scope() as s:
        s.execute(update(Run).where(Run.id == run_id, Run.lease_owner == WORKER_ID)
                  .values(lease_owner=None, lease_until=None))


def orphans() -> list[int]:
    """Live runs nobody holds a fresh lease on."""
    at = now()
    with session_scope() as s:
        q = select(Run.id).where(Run.status.in_(LIVE), or_(Run.lease_owner.is_(None), Run.lease_until.is_(None),
                                                            Run.lease_until < at))
        return list(s.scalars(q))


def owner(run_id: int) -> str | None:
    with session_scope() as s:
        run = s.get(Run, run_id)
        return run.lease_owner if run else None
