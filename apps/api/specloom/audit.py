"""Append-only, hash-chained audit log (enterprise.md §2)."""

from __future__ import annotations

import hashlib
import json
import threading
from typing import Any

from sqlalchemy import select

from .db import session_scope
from .models import AuditEntry

GENESIS = "0" * 64


def _ts(value) -> str:
    """Stable timestamp text: databases differ in whether they keep the timezone."""
    return value.replace(tzinfo=None).isoformat(timespec="microseconds")
_lock = threading.Lock()


def _digest(prev: str, actor: str, action: str, target: str, details: dict[str, Any], ts: str) -> str:
    body = json.dumps({"prev": prev, "actor": actor, "action": action, "target": target, "details": details,
                       "ts": ts}, sort_keys=True, default=str)
    return hashlib.sha256(body.encode()).hexdigest()


def record(actor: str, action: str, target: str, details: dict[str, Any] | None = None, tenant: str | None = None) -> None:
    from .tenancy import DEFAULT, current

    tenant = tenant or current() or DEFAULT
    details = {**(details or {}), **({"tenant": tenant} if tenant != DEFAULT else {})}  # tenant is part of the hash
    with _lock, session_scope() as s:
        last = s.scalar(select(AuditEntry).order_by(AuditEntry.id.desc()).limit(1))
        prev = last.hash if last else GENESIS
        entry = AuditEntry(actor=actor, action=action, target=target, details=details, prev_hash=prev, hash="",
                           tenant=tenant)
        s.add(entry)
        s.flush()
        entry.hash = _digest(prev, actor, action, target, details, _ts(entry.ts))


def entries(limit: int = 500, tenant: str | None = None) -> list[dict[str, Any]]:
    with session_scope() as s:
        q = select(AuditEntry)
        if tenant is not None:
            q = q.where(AuditEntry.tenant == tenant)
        rows = s.scalars(q.order_by(AuditEntry.id.desc()).limit(limit))
        return [{"id": r.id, "ts": r.ts.isoformat(), "actor": r.actor, "action": r.action, "target": r.target,
                 "details": r.details, "hash": r.hash} for r in rows]


def verify() -> dict[str, Any]:
    with session_scope() as s:
        rows = list(s.scalars(select(AuditEntry).order_by(AuditEntry.id)))
        from .models import AuditCheckpoint

        checkpoint = s.scalar(select(AuditCheckpoint).order_by(AuditCheckpoint.id.desc()).limit(1))
        prev = checkpoint.last_hash if checkpoint else GENESIS  # older entries were exported, then removed
        for r in rows:
            expected = _digest(prev, r.actor, r.action, r.target, r.details or {}, _ts(r.ts))
            if r.prev_hash != prev or r.hash != expected:
                return {"ok": False, "entries": len(rows), "broken_at": r.id}
            prev = r.hash
        return {"ok": True, "entries": len(rows), "broken_at": None}
