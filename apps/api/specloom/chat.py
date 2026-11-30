"""Approvals and notifications in chat (docs/specs/integrations.md §Chat).

Slack (interactive): "approval.needed" posts a message with Approve / Request changes buttons to
SPECLOOM_SLACK_CHANNEL (bot token SLACK_BOT_TOKEN). A button click comes back to POST /integrations/slack/actions,
signed by Slack (SLACK_SIGNING_SECRET, checked with HMAC and a 5-minute replay window). The clicking user's Slack
email is looked up and must hold the approver role, exactly like in the portal (approvals.decide). Requesting changes
needs a comment, so that button opens the approval in SpecLoom.

Microsoft Teams: approval and run messages are posted as Adaptive Cards to a Teams Workflows webhook
(SPECLOOM_TEAMS_WEBHOOK_URL) with buttons that open the approval in SpecLoom (sign-in and roles apply there).
"""

from __future__ import annotations

import hashlib
import hmac
import json
import os
import time
from typing import Any
from urllib.parse import parse_qs

from .integrations import _cred, client


def portal(path: str) -> str:
    return os.environ.get("SPECLOOM_PORTAL_URL", "http://localhost:3000").rstrip("/") + path


def slack_blocks(data: dict[str, Any]) -> list[dict[str, Any]]:
    link = portal(f"/runs/{data.get('run_id')}")
    return [
        {"type": "section", "text": {"type": "mrkdwn", "text": f"*Approval needed* ({data.get('approver_role')}): "
                                                               f"{data.get('title')}\n{data.get('product', '')}"}},
        {"type": "actions", "elements": [
            {"type": "button", "style": "primary", "text": {"type": "plain_text", "text": "Approve"},
             "action_id": "specloom_approve", "value": f"approve:{data.get('approval')}"},
            {"type": "button", "text": {"type": "plain_text", "text": "Review / request changes"},
             "action_id": "specloom_open", "url": link},
        ]},
    ]


def slack(event: Any, cfg: dict[str, Any]) -> None:
    if event.kind not in ("approval.needed", "run.passed", "run.failed"):
        return
    token = _cred("SLACK_BOT_TOKEN", event.tenant)
    channel = cfg.get("channel") or os.environ.get("SPECLOOM_SLACK_CHANNEL", "")
    if not token or not channel:
        raise RuntimeError("Slack needs SLACK_BOT_TOKEN and a channel")
    data = event.payload
    if event.kind == "approval.needed":
        body: dict[str, Any] = {"channel": channel, "text": f"Approval needed: {data.get('title')}",
                                "blocks": slack_blocks(data)}
    else:
        body = {"channel": channel, "text": f"Run {data.get('run_id')} {event.kind.split('.')[1]}"
                                            f"{': ' + str(data.get('error')) if data.get('error') else ''} — "
                                            f"{portal('/runs/' + str(data.get('run_id')))}"}
    with client() as http:
        resp = http.post("https://slack.com/api/chat.postMessage", json=body,
                         headers={"Authorization": f"Bearer {token}"})
        resp.raise_for_status()
        if not resp.json().get("ok"):
            raise RuntimeError(f"Slack: {resp.json().get('error')}")


def teams(event: Any, cfg: dict[str, Any]) -> None:
    if event.kind not in ("approval.needed", "run.passed", "run.failed"):
        return
    url = cfg.get("webhook_url") or os.environ.get("SPECLOOM_TEAMS_WEBHOOK_URL", "")
    if not url.startswith("https://"):
        raise RuntimeError("Teams needs an https Workflows webhook URL")
    data = event.payload
    title = (f"Approval needed ({data.get('approver_role')}): {data.get('title')}" if event.kind == "approval.needed"
             else f"Run {data.get('run_id')} {event.kind.split('.')[1]}")
    card = {"type": "AdaptiveCard", "version": "1.4", "body": [
        {"type": "TextBlock", "text": title, "weight": "Bolder", "wrap": True},
        {"type": "TextBlock", "text": str(data.get("product") or data.get("error") or ""), "wrap": True}],
        "actions": [{"type": "Action.OpenUrl", "title": "Open in SpecLoom",
                     "url": portal(f"/runs/{data.get('run_id')}")}]}
    with client() as http:
        http.post(url, json={"type": "message", "attachments": [
            {"contentType": "application/vnd.microsoft.card.adaptive", "content": card}]}).raise_for_status()


def verify_slack(headers: dict[str, str], body: bytes, now: float | None = None) -> None:
    secret = _cred("SLACK_SIGNING_SECRET", "default")
    stamp = headers.get("x-slack-request-timestamp", "")
    signature = headers.get("x-slack-signature", "")
    if not secret or not stamp.isdigit() or abs((now or time.time()) - int(stamp)) > 300:
        raise PermissionError("Missing or stale Slack signature")
    expected = "v0=" + hmac.new(secret.encode(), f"v0:{stamp}:".encode() + body, hashlib.sha256).hexdigest()
    if not hmac.compare_digest(expected, signature):
        raise PermissionError("Bad Slack signature")


def slack_user_email(user_id: str) -> str:
    token = _cred("SLACK_BOT_TOKEN", "default")
    with client() as http:
        resp = http.get("https://slack.com/api/users.info", params={"user": user_id},
                        headers={"Authorization": f"Bearer {token}"})
        resp.raise_for_status()
        email = (resp.json().get("user") or {}).get("profile", {}).get("email", "")
    if not email:
        raise PermissionError("Your Slack profile has no email SpecLoom can match (users:read.email scope)")
    return str(email).lower()


def parse_action(body: bytes) -> tuple[str, int, str]:
    """-> (action, approval id, slack user id) from Slack's form-encoded interaction payload."""
    payload = json.loads(parse_qs(body.decode())["payload"][0])
    action = (payload.get("actions") or [{}])[0]
    verb, _, approval = str(action.get("value", "")).partition(":")
    return verb, int(approval or 0), str((payload.get("user") or {}).get("id", ""))
