"""Prompt logging (docs/specs/enterprise.md §Prompt logging). On by default (SPECLOOM_PROMPT_LOG=off disables it);
everything stored is redacted first; kept SPECLOOM_PROMPT_LOG_RETENTION_DAYS (default 90)."""

from __future__ import annotations

import hashlib
import os
from datetime import UTC, datetime, timedelta
from typing import Any

from sqlalchemy import delete, select

from .db import session_scope
from .models import PromptLog
from .redaction import redact

MAX_CHARS = 200_000


def enabled() -> bool:
    return os.environ.get("SPECLOOM_PROMPT_LOG", "on").lower() not in ("off", "0", "false")


def model_of(harness: Any, tier: str) -> str:
    try:
        return str(harness._model(tier) or "") if hasattr(harness, "_model") else ""
    except Exception:  # noqa: BLE001 - logging must never break a task
        return ""


def record(tenant: str, run_id: int, node_key: str, loop: int, harness_id: str, model: str, prompt: str,
           response: str = "") -> str:
    digest = hashlib.sha256(prompt.encode()).hexdigest()
    if not enabled():
        return digest
    clean_prompt, counts = redact(prompt[:MAX_CHARS])
    clean_response, more = redact(response[:20_000])
    for k, v in more.items():
        counts[k] = counts.get(k, 0) + v
    with session_scope() as s:
        s.add(PromptLog(tenant=tenant, run_id=run_id, node_key=node_key, loop=loop, harness=harness_id, model=model,
                        prompt_sha256=digest, prompt=clean_prompt, response=clean_response, redactions=counts))
    return digest


def for_run(run_id: int) -> list[dict[str, Any]]:
    with session_scope() as s:
        rows = s.scalars(select(PromptLog).where(PromptLog.run_id == run_id).order_by(PromptLog.id))
        return [{"node": r.node_key, "loop": r.loop, "harness": r.harness, "model": r.model, "sha256": r.prompt_sha256,
                 "redactions": r.redactions, "prompt": r.prompt, "response": r.response,
                 "at": r.created_at.isoformat()} for r in rows]


def purge() -> int:
    days = int(os.environ.get("SPECLOOM_PROMPT_LOG_RETENTION_DAYS", "90"))
    with session_scope() as s:
        result = s.execute(delete(PromptLog).where(PromptLog.created_at < datetime.now(UTC) - timedelta(days=days)))
        return int(getattr(result, "rowcount", 0) or 0)
