"""Integrations: outbound webhooks and two-way tool sync (docs/specs/integrations.md).

Every interesting thing that happens (run finished, approval needed, CR raised or delivered, deviation, external
dependency opened) is written to the outbox. The worker delivers outbox events with retries:

- webhooks     signed JSON POST (header X-SpecLoom-Signature: sha256=<HMAC of the body>), per subscription
- Jira         a CR becomes an issue; its status moves the issue through the workflow; links come back
- Azure Boards a CR becomes a work item (JSON Patch), state follows the CR
- ServiceNow   an external dependency or an infra request becomes a change/request record with the fixed asks

Tool credentials are sealed keys or environment variables (JIRA_URL/JIRA_EMAIL/JIRA_API_TOKEN, AZURE_DEVOPS_ORG_URL/
AZURE_DEVOPS_PAT, SERVICENOW_URL/SERVICENOW_USER/SERVICENOW_PASSWORD). Which systems a company uses is set in its
Org Profile under `integrations:`.
"""

from __future__ import annotations

import base64
import hashlib
import hmac
import json
import logging
import os
import secrets
from datetime import UTC, datetime
from typing import Any

import httpx
from sqlalchemy import select

from .db import session_scope
from .models import IntegrationLink, OutboxEvent, WebhookSubscription

log = logging.getLogger("specloom.integrations")
MAX_ATTEMPTS = 8
EVENTS = ("run.passed", "run.failed", "approval.needed", "approval.decided", "cr.raised", "cr.status",
          "deviation", "external.opened", "release")
_transport: httpx.BaseTransport | None = None  # tests inject a MockTransport


def client() -> httpx.Client:
    return httpx.Client(timeout=20, transport=_transport) if _transport else httpx.Client(timeout=20)


def emit(kind: str, payload: dict[str, Any], tenant: str = "default") -> None:
    """Queue an event. Never raises into the caller (delivery must not break delivery of software)."""
    try:
        with session_scope() as s:
            s.add(OutboxEvent(tenant=tenant, kind=kind, payload=payload))
    except Exception:  # pragma: no cover - defensive
        log.exception("could not queue %s", kind)


# ---------------------------------------------------------------------------- webhooks


def subscribe(url: str, events: list[str], actor: str, tenant: str, public_b64: str | None) -> dict[str, Any]:
    from . import secrets_store

    if not url.startswith("https://"):
        raise ValueError("Webhook URLs must be https")
    unknown = set(events) - set(EVENTS)
    if unknown:
        raise ValueError(f"Unknown events: {sorted(unknown)}")
    if not public_b64:
        raise ValueError("No worker with SPECLOOM_SECRET_KEY is online to seal the signing secret")
    secret = "whsec_" + secrets.token_urlsafe(32)
    with session_scope() as s:
        row = WebhookSubscription(tenant=tenant, url=url, events=events, created_by=actor,
                                  secret_hash=hashlib.sha256(secret.encode()).hexdigest(), secret_sealed="")
        s.add(row)
        s.flush()
        row.secret_sealed = secrets_store.seal(public_b64, f"webhook-{row.id}", tenant, secret)
        sub_id = row.id
    return {"id": sub_id, "url": url, "events": events, "secret": secret,
            "note": "Shown once. Verify X-SpecLoom-Signature with it."}


def sign(secret: str, body: bytes) -> str:
    return "sha256=" + hmac.new(secret.encode(), body, hashlib.sha256).hexdigest()


def _webhooks(event: OutboxEvent) -> None:
    from . import secrets_store

    with session_scope() as s:
        subs = [(w.id, w.url, w.secret_sealed, w.tenant) for w in s.scalars(
            select(WebhookSubscription).where(WebhookSubscription.tenant == event.tenant,
                                              WebhookSubscription.active.is_(True)))
            if not w.events or event.kind in w.events]
    body = json.dumps({"id": event.id, "kind": event.kind, "tenant": event.tenant,
                       "created_at": event.created_at.isoformat(), "data": event.payload}).encode()
    with client() as http:
        for sub_id, url, sealed, tenant in subs:
            secret = secrets_store.open_sealed(sealed, f"webhook-{sub_id}", tenant)
            resp = http.post(url, content=body, headers={"Content-Type": "application/json",
                                                         "X-SpecLoom-Event": event.kind,
                                                         "X-SpecLoom-Signature": sign(secret, body)})
            with session_scope() as s:
                row = s.get(WebhookSubscription, sub_id)
                if row:
                    row.last_status = f"{resp.status_code} at {datetime.now(UTC):%Y-%m-%d %H:%M}"
            resp.raise_for_status()


# ---------------------------------------------------------------------------- tool sync


def _cred(name: str, tenant: str) -> str:
    value = os.environ.get(name, "")
    if not value:
        try:
            from . import secrets_store

            value = secrets_store.get(name, tenant) or ""
        except Exception:  # noqa: BLE001 - no sealed store configured
            value = ""
    return value


def _link(tenant: str, system: str, local_ref: str) -> IntegrationLink | None:
    with session_scope() as s:
        row = s.scalar(select(IntegrationLink).where(IntegrationLink.tenant == tenant, IntegrationLink.system == system,
                                                     IntegrationLink.local_ref == local_ref))
        if row is not None:
            s.expunge(row)
        return row


def _save_link(tenant: str, system: str, local_ref: str, remote_id: str, url: str, status: str) -> None:
    with session_scope() as s:
        row = s.scalar(select(IntegrationLink).where(IntegrationLink.tenant == tenant, IntegrationLink.system == system,
                                                     IntegrationLink.local_ref == local_ref))
        if row is None:
            s.add(IntegrationLink(tenant=tenant, system=system, local_ref=local_ref, remote_id=remote_id, url=url,
                                  status=status))
        else:
            row.status, row.updated_at = status, datetime.now(UTC)


JIRA_STATUS = {"approved": "Selected for Development", "in_progress": "In Progress", "delivered": "Done",
               "rejected": "Won't Do", "cancelled": "Won't Do", "failed": "Blocked"}
BOARDS_STATE = {"proposed": "New", "approved": "Approved", "in_progress": "Committed", "delivered": "Done",
                "rejected": "Removed", "cancelled": "Removed", "failed": "Committed"}


def jira(event: OutboxEvent, cfg: dict[str, Any]) -> None:
    base = (cfg.get("url") or _cred("JIRA_URL", event.tenant)).rstrip("/")
    email, token = _cred("JIRA_EMAIL", event.tenant), _cred("JIRA_API_TOKEN", event.tenant)
    if not (base.startswith("https://") and email and token):
        raise RuntimeError("Jira needs JIRA_URL (https), JIRA_EMAIL and JIRA_API_TOKEN")
    auth = "Basic " + base64.b64encode(f"{email}:{token}".encode()).decode()
    data = event.payload
    ref = f"{data.get('product')}#{data.get('ref')}"
    with client() as http:
        link = _link(event.tenant, "jira", ref)
        if event.kind == "cr.raised" and link is None:
            body = {"fields": {"project": {"key": cfg.get("project", "SPEC")}, "issuetype": {"name": cfg.get(
                "issue_type", "Story")}, "summary": f"{data.get('ref')}: {data.get('title')}"[:250],
                "description": {"type": "doc", "version": 1, "content": [{"type": "paragraph", "content": [
                    {"type": "text", "text": str(data.get("description") or data.get("title"))[:30000]}]}]},
                "labels": ["specloom", str(data.get("ref", "")).lower()]}}
            resp = http.post(f"{base}/rest/api/3/issue", json=body, headers={"Authorization": auth})
            resp.raise_for_status()
            key = resp.json()["key"]
            _save_link(event.tenant, "jira", ref, key, f"{base}/browse/{key}", "proposed")
        elif event.kind == "cr.status" and link is not None:
            target = JIRA_STATUS.get(str(data.get("status")))
            if not target:
                return
            resp = http.get(f"{base}/rest/api/3/issue/{link.remote_id}/transitions", headers={"Authorization": auth})
            resp.raise_for_status()
            match = next((t for t in resp.json().get("transitions", []) if t["to"]["name"].lower() == target.lower()
                          or t["name"].lower() == target.lower()), None)
            if match:
                http.post(f"{base}/rest/api/3/issue/{link.remote_id}/transitions", json={"transition": {
                    "id": match["id"]}}, headers={"Authorization": auth}).raise_for_status()
            _save_link(event.tenant, "jira", ref, link.remote_id, link.url, str(data.get("status")))


def azure_boards(event: OutboxEvent, cfg: dict[str, Any]) -> None:
    org_url = (cfg.get("org_url") or _cred("AZURE_DEVOPS_ORG_URL", event.tenant)).rstrip("/")
    pat = _cred("AZURE_DEVOPS_PAT", event.tenant)
    project = cfg.get("project", "")
    if not (org_url.startswith("https://") and pat and project):
        raise RuntimeError("Azure Boards needs AZURE_DEVOPS_ORG_URL (https), AZURE_DEVOPS_PAT and a project")
    auth = "Basic " + base64.b64encode(f":{pat}".encode()).decode()
    headers = {"Authorization": auth, "Content-Type": "application/json-patch+json"}
    data = event.payload
    ref = f"{data.get('product')}#{data.get('ref')}"
    with client() as http:
        link = _link(event.tenant, "azure-boards", ref)
        if event.kind == "cr.raised" and link is None:
            kind = cfg.get("work_item_type", "User Story")
            ops = [{"op": "add", "path": "/fields/System.Title", "value": f"{data.get('ref')}: {data.get('title')}"},
                   {"op": "add", "path": "/fields/System.Description", "value": str(data.get("description") or "")},
                   {"op": "add", "path": "/fields/System.Tags", "value": f"specloom; {data.get('ref')}"}]
            resp = http.post(f"{org_url}/{project}/_apis/wit/workitems/${kind}?api-version=7.1", json=ops,
                             headers=headers)
            resp.raise_for_status()
            item = resp.json()
            _save_link(event.tenant, "azure-boards", ref, str(item["id"]),
                       item.get("_links", {}).get("html", {}).get("href", ""), "proposed")
        elif event.kind == "cr.status" and link is not None:
            state = BOARDS_STATE.get(str(data.get("status")))
            if state:
                http.patch(f"{org_url}/{project}/_apis/wit/workitems/{link.remote_id}?api-version=7.1",
                           json=[{"op": "add", "path": "/fields/System.State", "value": state}],
                           headers=headers).raise_for_status()
                _save_link(event.tenant, "azure-boards", ref, link.remote_id, link.url, str(data.get("status")))


def servicenow(event: OutboxEvent, cfg: dict[str, Any]) -> None:
    """External dependencies and infra requests become ServiceNow records the infra/network team works from."""
    if event.kind != "external.opened":
        return
    base = (cfg.get("url") or _cred("SERVICENOW_URL", event.tenant)).rstrip("/")
    user, password = _cred("SERVICENOW_USER", event.tenant), _cred("SERVICENOW_PASSWORD", event.tenant)
    if not (base.startswith("https://") and user and password):
        raise RuntimeError("ServiceNow needs SERVICENOW_URL (https), SERVICENOW_USER and SERVICENOW_PASSWORD")
    data = event.payload
    ref = f"run:{data.get('run_id')}/{data.get('ask_id')}"
    if _link(event.tenant, "servicenow", ref):
        return
    asks = "\n".join(f"{i}. {a.get('ask')} (proven by: {a.get('check', {}).get('kind', 'manual')})"
                     for i, a in enumerate(data.get("asks") or [], 1))
    table = cfg.get("table", "change_request")
    body = {"short_description": f"{data.get('ask_id')}: {data.get('title')}"[:160],
            "description": f"Requested by SpecLoom for {data.get('product')}.\n\nFixed asks:\n{asks}\n\nAnswer in "
                           f"docs/external/{data.get('ask_id')}.yaml; SpecLoom checks each ask.",
            "assignment_group": cfg.get("assignment_group", ""), "category": cfg.get("category", "Network")}
    with client() as http:
        resp = http.post(f"{base}/api/now/table/{table}", json=body, auth=(user, password),
                         headers={"Accept": "application/json"})
        resp.raise_for_status()
        result = resp.json().get("result", {})
        _save_link(event.tenant, "servicenow", ref, str(result.get("number") or result.get("sys_id")),
                   f"{base}/nav_to.do?uri={table}.do?sys_id={result.get('sys_id', '')}", "open")


def _chat(name: str):
    def handler(event: OutboxEvent, cfg: dict[str, Any]) -> None:
        from . import chat

        getattr(chat, name)(event, cfg)

    return handler


SYSTEMS = {"jira": jira, "azure-boards": azure_boards, "servicenow": servicenow, "slack": _chat("slack"),
           "teams": _chat("teams")}


def _org_integrations(tenant: str) -> dict[str, Any]:
    from . import packs, tenancy

    org_id = os.environ.get("SPECLOOM_ORG_PROFILE", "default")
    info = tenancy.get(tenant) if tenant != "default" else None
    if info and info.get("org_profile"):
        org_id = info["org_profile"]
    try:
        return dict(packs.get_org_profile(org_id).get("integrations") or {})
    except packs.PackError:
        return {}


def deliver_pending(limit: int = 50) -> int:
    """Worker: deliver queued events (webhooks + configured tools). Returns how many were delivered."""
    with session_scope() as s:
        rows = list(s.scalars(select(OutboxEvent).where(OutboxEvent.delivered.is_(False),
                                                        OutboxEvent.attempts < MAX_ATTEMPTS)
                              .order_by(OutboxEvent.id).limit(limit)))
        for r in rows:
            s.expunge(r)
    done = 0
    for event in rows:
        errors = []
        try:
            _webhooks(event)
        except Exception as exc:  # noqa: BLE001 - record and retry later
            errors.append(f"webhook: {exc}")
        for name, cfg in _org_integrations(event.tenant).items():
            handler = SYSTEMS.get(name)
            if handler and (cfg or {}).get("enabled", True):
                try:
                    handler(event, cfg or {})
                except Exception as exc:  # noqa: BLE001 - record and retry later
                    errors.append(f"{name}: {exc}")
        with session_scope() as s:
            row = s.get(OutboxEvent, event.id)
            if row is None:
                continue
            row.attempts += 1
            row.delivered = not errors
            row.last_error = "; ".join(errors)[:2000] or None
        done += 0 if errors else 1
    return done


def links(tenant: str, local_ref_prefix: str = "") -> list[dict[str, Any]]:
    with session_scope() as s:
        q = select(IntegrationLink).where(IntegrationLink.tenant == tenant)
        return [{"system": r.system, "local_ref": r.local_ref, "remote_id": r.remote_id, "url": r.url,
                 "status": r.status} for r in s.scalars(q) if r.local_ref.startswith(local_ref_prefix)]
