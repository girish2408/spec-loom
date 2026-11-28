"""Webhook notifications for reviews over time (enterprise.md §6). Teams- and Slack-compatible JSON."""

from __future__ import annotations

import logging
import os
import threading

import httpx

log = logging.getLogger("specloom.notify")


def notify(kind: str, text: str, run_id: int | None = None) -> None:
    """Fire-and-forget POST to SPECLOOM_WEBHOOK_URL. Never raises; never blocks the runner."""
    url = os.environ.get("SPECLOOM_WEBHOOK_URL")
    if not url:
        return
    portal = os.environ.get("SPECLOOM_PORTAL_URL", "http://localhost:3000").rstrip("/")
    link = f"{portal}/runs/{run_id}" if run_id else portal
    payload = {"text": f"[SpecLoom] {text}\n{link}", "kind": kind, "run_id": run_id, "link": link}

    def send() -> None:
        try:
            httpx.post(url, json=payload, timeout=10)
        except httpx.HTTPError as exc:
            log.warning("webhook failed: %s", exc)

    threading.Thread(target=send, daemon=True).start()
