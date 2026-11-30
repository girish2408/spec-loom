"""SCIM 2.0 provisioning (RFC 7643/7644) for Entra ID, Okta and other identity providers.

The identity provider creates, updates and deactivates SpecLoom users and groups. Effects:
- a deactivated or deleted user cannot sign in (OIDC or proxy) and their personal access tokens are revoked
- group memberships feed role mapping (Org Profile `access:` lists group names)

Auth: `Authorization: Bearer <SPECLOOM_SCIM_TOKEN>`; users land in SPECLOOM_SCIM_TENANT (default "default").
"""

from __future__ import annotations

import os
import secrets
import uuid
from datetime import UTC, datetime
from typing import Any

from sqlalchemy import select

from .db import session_scope
from .models import ApiToken, ScimGroup, ScimUser

USER_SCHEMA = "urn:ietf:params:scim:schemas:core:2.0:User"
GROUP_SCHEMA = "urn:ietf:params:scim:schemas:core:2.0:Group"
LIST_SCHEMA = "urn:ietf:params:scim:api:messages:2.0:ListResponse"
PATCH_SCHEMA = "urn:ietf:params:scim:api:messages:2.0:PatchOp"


class ScimError(Exception):
    def __init__(self, status: int, detail: str) -> None:
        super().__init__(detail)
        self.status, self.detail = status, detail


def authorize(header: str) -> str:
    expected = os.environ.get("SPECLOOM_SCIM_TOKEN", "")
    token = header.removeprefix("Bearer ").strip()
    if not expected or not token or not secrets.compare_digest(token, expected):
        raise ScimError(401, "Invalid SCIM token")
    return os.environ.get("SPECLOOM_SCIM_TENANT", "default")


def _user(u: ScimUser) -> dict[str, Any]:
    return {"schemas": [USER_SCHEMA], "id": u.id, "externalId": u.external_id, "userName": u.user_name,
            "displayName": u.display_name, "active": u.active, "emails": [{"value": u.user_name, "primary": True}],
            "groups": [{"value": g} for g in (u.groups or [])],
            "meta": {"resourceType": "User", "lastModified": u.updated_at.isoformat()}}


def _group(g: ScimGroup) -> dict[str, Any]:
    return {"schemas": [GROUP_SCHEMA], "id": g.id, "displayName": g.display_name,
            "members": [{"value": m} for m in (g.members or [])], "meta": {"resourceType": "Group"}}


def _listing(items: list[dict[str, Any]], start: int, count: int) -> dict[str, Any]:
    page = items[max(0, start - 1):max(0, start - 1) + count]
    return {"schemas": [LIST_SCHEMA], "totalResults": len(items), "startIndex": start, "itemsPerPage": len(page),
            "Resources": page}


def _filter_value(flt: str | None, attr: str) -> str | None:
    if not flt:
        return None
    parts = flt.split(" eq ", 1)
    if len(parts) == 2 and parts[0].strip().lower() == attr.lower():
        return parts[1].strip().strip('"')
    raise ScimError(400, f"Only '{attr} eq \"…\"' filters are supported")


def _revoke_tokens(s, email: str) -> None:
    for t in s.scalars(select(ApiToken).where(ApiToken.subject == email, ApiToken.revoked_at.is_(None))):
        t.revoked_at = datetime.now(UTC)


def _sync_groups(s, tenant: str) -> None:
    """Group membership is stored on both sides; users' group names feed role mapping."""
    names: dict[str, list[str]] = {}
    for g in s.scalars(select(ScimGroup).where(ScimGroup.tenant == tenant)):
        for member in g.members or []:
            names.setdefault(member, []).append(g.display_name)
    for u in s.scalars(select(ScimUser).where(ScimUser.tenant == tenant)):
        u.groups = sorted(names.get(u.id, []))


# ---------------------------------------------------------------------------- users


def list_users(tenant: str, flt: str | None, start: int = 1, count: int = 100) -> dict[str, Any]:
    wanted = _filter_value(flt, "userName")
    with session_scope() as s:
        q = select(ScimUser).where(ScimUser.tenant == tenant)
        if wanted:
            q = q.where(ScimUser.user_name == wanted.lower())
        return _listing([_user(u) for u in s.scalars(q.order_by(ScimUser.user_name))], start, count)


def create_user(tenant: str, body: dict[str, Any]) -> dict[str, Any]:
    name = str(body.get("userName") or "").strip().lower()
    if "@" not in name:
        raise ScimError(400, "userName must be an email address")
    with session_scope() as s:
        if s.scalar(select(ScimUser).where(ScimUser.tenant == tenant, ScimUser.user_name == name)):
            raise ScimError(409, "User already exists")
        u = ScimUser(id=str(uuid.uuid4()), tenant=tenant, user_name=name, external_id=body.get("externalId"),
                     display_name=str(body.get("displayName") or name), active=bool(body.get("active", True)))
        s.add(u)
        s.flush()
        return _user(u)


def get_user(tenant: str, user_id: str) -> dict[str, Any]:
    with session_scope() as s:
        u = s.get(ScimUser, user_id)
        if u is None or u.tenant != tenant:
            raise ScimError(404, "User not found")
        return _user(u)


def replace_user(tenant: str, user_id: str, body: dict[str, Any]) -> dict[str, Any]:
    return patch_user(tenant, user_id, {"Operations": [{"op": "replace", "value": {
        k: body[k] for k in ("displayName", "active", "externalId") if k in body}}]})


def patch_user(tenant: str, user_id: str, body: dict[str, Any]) -> dict[str, Any]:
    with session_scope() as s:
        u = s.get(ScimUser, user_id)
        if u is None or u.tenant != tenant:
            raise ScimError(404, "User not found")
        for op in body.get("Operations") or []:
            kind = str(op.get("op", "")).lower()
            path, value = op.get("path"), op.get("value")
            updates = value if isinstance(value, dict) and not path else {path: value} if path else {}
            if kind not in ("replace", "add"):
                continue
            for key, val in updates.items():
                if key == "active":
                    u.active = val if isinstance(val, bool) else str(val).lower() == "true"
                elif key == "displayName":
                    u.display_name = str(val)
                elif key == "externalId":
                    u.external_id = str(val)
        if not u.active:
            _revoke_tokens(s, u.user_name)
        u.updated_at = datetime.now(UTC)
        return _user(u)


def delete_user(tenant: str, user_id: str) -> None:
    with session_scope() as s:
        u = s.get(ScimUser, user_id)
        if u is None or u.tenant != tenant:
            raise ScimError(404, "User not found")
        _revoke_tokens(s, u.user_name)
        u.active = False  # kept (inactive) so the audit trail still resolves who did what
        u.updated_at = datetime.now(UTC)


# ---------------------------------------------------------------------------- groups


def list_groups(tenant: str, flt: str | None, start: int = 1, count: int = 100) -> dict[str, Any]:
    wanted = _filter_value(flt, "displayName")
    with session_scope() as s:
        q = select(ScimGroup).where(ScimGroup.tenant == tenant)
        if wanted:
            q = q.where(ScimGroup.display_name == wanted)
        return _listing([_group(g) for g in s.scalars(q.order_by(ScimGroup.display_name))], start, count)


def create_group(tenant: str, body: dict[str, Any]) -> dict[str, Any]:
    name = str(body.get("displayName") or "").strip()
    if not name:
        raise ScimError(400, "displayName is required")
    with session_scope() as s:
        g = ScimGroup(id=str(uuid.uuid4()), tenant=tenant, display_name=name,
                      members=[str(m.get("value")) for m in body.get("members") or []])
        s.add(g)
        s.flush()
        _sync_groups(s, tenant)
        return _group(g)


def patch_group(tenant: str, group_id: str, body: dict[str, Any]) -> dict[str, Any]:
    with session_scope() as s:
        g = s.get(ScimGroup, group_id)
        if g is None or g.tenant != tenant:
            raise ScimError(404, "Group not found")
        members = set(g.members or [])
        for op in body.get("Operations") or []:
            kind, path, value = str(op.get("op", "")).lower(), str(op.get("path") or ""), op.get("value")
            if path.startswith("members[") and kind == "remove":  # members[value eq "id"]
                members.discard(path.split('"')[1] if '"' in path else "")
            elif path == "members" or (not path and isinstance(value, dict) and "members" in value):
                items = value if isinstance(value, list) else (value or {}).get("members", [])
                ids = {str(m.get("value")) for m in items or []}
                members = (members | ids) if kind == "add" else (members - ids) if kind == "remove" else ids
            elif kind == "replace" and (path == "displayName" or isinstance(value, dict)):
                g.display_name = str(value if path else value.get("displayName", g.display_name))
        g.members = sorted(members)
        s.flush()
        _sync_groups(s, tenant)
        return _group(g)


def delete_group(tenant: str, group_id: str) -> None:
    with session_scope() as s:
        g = s.get(ScimGroup, group_id)
        if g is None or g.tenant != tenant:
            raise ScimError(404, "Group not found")
        s.delete(g)
        s.flush()
        _sync_groups(s, tenant)


def status_for(email: str) -> tuple[bool | None, list[str]]:
    """(active, groups) for a provisioned user; (None, []) when SCIM does not manage this person."""
    with session_scope() as s:
        u = s.scalar(select(ScimUser).where(ScimUser.user_name == email.lower()))
        return (None, []) if u is None else (u.active, list(u.groups or []))


SERVICE_PROVIDER_CONFIG = {
    "schemas": ["urn:ietf:params:scim:schemas:core:2.0:ServiceProviderConfig"],
    "patch": {"supported": True}, "bulk": {"supported": False, "maxOperations": 0, "maxPayloadSize": 0},
    "filter": {"supported": True, "maxResults": 200}, "changePassword": {"supported": False},
    "sort": {"supported": False}, "etag": {"supported": False},
    "authenticationSchemes": [{"type": "oauthbearertoken", "name": "Bearer token", "primary": True,
                               "description": "SPECLOOM_SCIM_TOKEN"}],
}
