"""Audit export to a SIEM, and audit retention (docs/specs/enterprise.md §Audit).

Delivery (worker, every minute, at least once, in order):
    SPECLOOM_SIEM_URL      https endpoint
    SPECLOOM_SIEM_FORMAT   splunk-hec (default; header "Authorization: Splunk <token>") | json (array of events,
                           bearer token — e.g. an HTTP collector, Elastic, Datadog, or a Sentinel/Log Analytics proxy)
    SPECLOOM_SIEM_TOKEN    the collector token
Export on demand: GET /audit/export?since_id=&format=jsonl|cef (CEF for ArcSight / QRadar style pipelines).

Retention: SPECLOOM_AUDIT_RETENTION_DAYS (default 400). Entries older than that are removed only after they were
delivered to the SIEM (or immediately past retention when no SIEM is configured and SPECLOOM_AUDIT_PURGE_UNEXPORTED=1).
A checkpoint keeps the hash chain verifiable.
"""

from __future__ import annotations

import json
import os
from datetime import UTC, datetime, timedelta
from typing import Any

import httpx
from sqlalchemy import delete, func, select

from . import __version__
from .db import session_scope
from .models import AuditCheckpoint, AuditEntry, SiemCursor

BATCH = 500
_transport: httpx.BaseTransport | None = None  # tests


def _event(e: AuditEntry) -> dict[str, Any]:
    return {"id": e.id, "time": e.ts.isoformat(), "tenant": e.tenant, "actor": e.actor, "action": e.action,
            "target": e.target, "details": e.details or {}, "hash": e.hash, "prev_hash": e.prev_hash}


def _cef_escape(value: str, header: bool = False) -> str:
    value = value.replace("\\", "\\\\")
    return value.replace("|", "\\|") if header else value.replace("=", "\\=").replace("\n", " ")


SEVERITY = {"approval": 5, "token": 7, "identity": 8, "webhook": 5, "key": 8, "run": 3, "node": 5}


def to_cef(e: dict[str, Any]) -> str:
    sev = SEVERITY.get(str(e["action"]).split(".")[0], 3)
    ext = (f"rt={e['time']} suser={_cef_escape(e['actor'])} act={_cef_escape(e['action'])} "
           f"cs1Label=target cs1={_cef_escape(e['target'])} cs2Label=tenant cs2={_cef_escape(e['tenant'])} "
           f"cs3Label=hash cs3={e['hash']} msg={_cef_escape(json.dumps(e['details'], sort_keys=True))}")
    return (f"CEF:0|SpecLoom|SpecLoom|{__version__}|{_cef_escape(e['action'], True)}|"
            f"{_cef_escape(e['action'], True)}|{sev}|{ext}")


def export(since_id: int = 0, limit: int = 5000, tenant: str | None = None) -> list[dict[str, Any]]:
    with session_scope() as s:
        q = select(AuditEntry).where(AuditEntry.id > since_id)
        if tenant:
            q = q.where(AuditEntry.tenant == tenant)
        return [_event(e) for e in s.scalars(q.order_by(AuditEntry.id).limit(limit))]


def _cursor(s) -> SiemCursor:
    row = s.get(SiemCursor, 1)
    if row is None:
        row = SiemCursor(id=1, last_id=0)
        s.add(row)
        s.flush()
    return row


def push_pending() -> int:
    url = os.environ.get("SPECLOOM_SIEM_URL", "")
    if not url:
        return 0
    if not url.startswith("https://"):
        raise RuntimeError("SPECLOOM_SIEM_URL must be https")
    fmt = os.environ.get("SPECLOOM_SIEM_FORMAT", "splunk-hec")
    token = os.environ.get("SPECLOOM_SIEM_TOKEN", "")
    with session_scope() as s:
        since = _cursor(s).last_id
    events = export(since, BATCH)
    if not events:
        return 0
    if fmt == "splunk-hec":
        body = "\n".join(json.dumps({"time": datetime.fromisoformat(e["time"]).timestamp(), "source": "specloom",
                                     "sourcetype": "specloom:audit", "event": e}) for e in events)
        headers = {"Authorization": f"Splunk {token}", "Content-Type": "application/json"}
    else:
        body = json.dumps(events)
        headers = {"Authorization": f"Bearer {token}", "Content-Type": "application/json"}
    client = httpx.Client(timeout=30, transport=_transport) if _transport else httpx.Client(timeout=30)
    try:
        with client:
            client.post(url, content=body, headers=headers).raise_for_status()
    except httpx.HTTPError as exc:
        with session_scope() as s:
            _cursor(s).last_error = str(exc)[:500]
        raise
    with session_scope() as s:
        cur = _cursor(s)
        cur.last_id, cur.last_error, cur.updated_at = events[-1]["id"], None, datetime.now(UTC)
    return len(events)


def retention() -> int:
    days = int(os.environ.get("SPECLOOM_AUDIT_RETENTION_DAYS", "400"))
    cutoff = datetime.now(UTC) - timedelta(days=days)
    with session_scope() as s:
        limit_id = s.scalar(select(func.max(AuditEntry.id)).where(AuditEntry.ts < cutoff))
        if not limit_id:
            return 0
        if os.environ.get("SPECLOOM_SIEM_URL"):
            limit_id = min(limit_id, _cursor(s).last_id)  # never remove what the SIEM has not received
        elif os.environ.get("SPECLOOM_AUDIT_PURGE_UNEXPORTED") != "1":
            return 0
        last = s.scalar(select(AuditEntry).where(AuditEntry.id <= limit_id).order_by(AuditEntry.id.desc()).limit(1))
        if last is None:
            return 0
        removed = s.execute(delete(AuditEntry).where(AuditEntry.id <= limit_id))
        count = int(getattr(removed, "rowcount", 0) or 0)
        s.add(AuditCheckpoint(through_id=limit_id, last_hash=last.hash, removed=count))
        return count
