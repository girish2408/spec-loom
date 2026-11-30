"""Authentication and role-based access (enterprise.md §2)."""

from __future__ import annotations

import hashlib
import ipaddress
import os
import secrets
from dataclasses import dataclass, field
from datetime import UTC, datetime

from fastapi import HTTPException, Request
from sqlalchemy import select

from .db import session_scope
from .models import ApiToken

BUILTIN_ROLES = {"viewer", "requester", "admin"}
TOKEN_PREFIX = "slt_"  # noqa: S105  # nosec B105 - token prefix, not a secret


@dataclass(frozen=True)
class Principal:
    subject: str
    roles: frozenset[str] = field(default_factory=frozenset)
    mode: str = "none"
    tenant: str = "default"

    @property
    def platform(self) -> bool:
        """Manages tenants and may see every tenant (tenancy.py)."""
        return "platform-admin" in self.roles or self.subject in ("bootstrap-admin", "local-admin")

    def can_see(self, tenant: str | None) -> bool:
        from . import tenancy

        return not tenancy.multi() or self.platform or (tenant or "default") == self.tenant

    def has(self, role: str) -> bool:
        if "admin" in self.roles:
            return True
        if role == "viewer":
            return bool(self.roles)
        return role in self.roles


def auth_mode() -> str:
    """Default is `token`. `none` (everyone is admin) is refused unless explicitly allowed for local development."""
    mode = os.environ.get("SPECLOOM_AUTH", "token").lower()
    if mode not in ("none", "token", "proxy", "oidc"):
        raise RuntimeError(f"SPECLOOM_AUTH must be token, oidc, proxy or none (got {mode})")
    if mode == "none" and os.environ.get("SPECLOOM_ALLOW_NO_AUTH") != "1":
        raise RuntimeError("SPECLOOM_AUTH=none gives every visitor admin rights. Use token or proxy; for local "
                           "development only, also set SPECLOOM_ALLOW_NO_AUTH=1.")
    return mode


BOOTSTRAP_SUBJECT = "bootstrap-admin"
BOOTSTRAP_PATHS = ("/auth/bootstrap", "/auth/me")


def bootstrap_consumed() -> bool:
    """The bootstrap token is single-use: once exchanged for a personal admin token it stops working."""
    with session_scope() as s:
        return s.scalar(select(ApiToken.id).where(ApiToken.created_by == BOOTSTRAP_SUBJECT).limit(1)) is not None


def hash_token(token: str) -> str:
    return hashlib.sha256(token.encode()).hexdigest()


def new_token() -> str:
    return TOKEN_PREFIX + secrets.token_urlsafe(32)


def _trusted(host: str | None) -> bool:
    nets = os.environ.get("SPECLOOM_TRUSTED_PROXY", "127.0.0.1/32,::1/128,172.16.0.0/12")
    if not host:
        return False
    try:
        addr = ipaddress.ip_address(host)
    except ValueError:
        return host == "testclient" and os.environ.get("SPECLOOM_TRUST_TESTCLIENT") == "1"
    return any(addr in ipaddress.ip_network(n.strip(), strict=False) for n in nets.split(",") if n.strip())


def roles_for_identity(email: str, groups: list[str]) -> frozenset[str]:
    """Org Profile `access`: role -> list of groups or emails; everyone authenticated gets `default_roles`."""
    from . import packs

    try:
        org = packs.get_org_profile(os.environ.get("SPECLOOM_ORG_PROFILE", "default"))
    except packs.PackError:
        org = {}
    access = org.get("access", {})
    roles = set(access.get("default_roles", ["viewer"]))
    ids = {email.lower(), *(g.lower() for g in groups)}
    for role, members in (access.get("roles") or {}).items():
        if ids & {str(m).lower() for m in members}:
            roles.add(role)
    return frozenset(roles)


def _scim_checked(email: str, groups: list[str]) -> list[str]:
    """A person the identity provider deactivated over SCIM cannot sign in; SCIM groups add to token groups."""
    from . import scim

    active, scim_groups = scim.status_for(email)
    if active is False:
        raise HTTPException(401, "This account was deactivated by your identity provider")
    return sorted(set(groups) | set(scim_groups))


def principal(request: Request) -> Principal:
    mode = auth_mode()
    if mode == "none":
        return Principal("local-admin", frozenset({"admin"}), "none")
    if mode == "oidc":
        header = request.headers.get("authorization", "")
        token = header.removeprefix("Bearer ").strip() if header.startswith("Bearer ") else ""
        if not token:
            raise HTTPException(401, "Sign in with your company account")
        if not token.startswith(TOKEN_PREFIX):  # personal tokens still work for automation (service accounts)
            from . import oidc

            try:
                who, claims_groups = oidc.identity(oidc.verify(token))
            except oidc.OidcError as exc:
                raise HTTPException(401, str(exc)) from exc
            claims_groups = _scim_checked(who, claims_groups)
            from . import tenancy

            org = (tenancy.for_email(who) or "default") if tenancy.multi() else "default"
            return Principal(who, roles_for_identity(who, claims_groups), "oidc", org)
    if mode == "proxy":
        if not _trusted(request.client.host if request.client else None):
            raise HTTPException(401, "Requests must come through the SSO proxy")
        email = request.headers.get("x-forwarded-email") or request.headers.get("x-forwarded-user")
        if not email:
            raise HTTPException(401, "Not signed in")
        groups = [g.strip() for g in request.headers.get("x-forwarded-groups", "").split(",") if g.strip()]
        groups = _scim_checked(email, groups)
        from . import tenancy

        tenant = "default"
        if tenancy.multi():
            header = os.environ.get("SPECLOOM_TENANT_HEADER", "x-specloom-tenant")
            tenant = request.headers.get(header) or tenancy.for_email(email)
        return Principal(email, roles_for_identity(email, groups), "proxy", tenant)
    # token mode
    header = request.headers.get("authorization", "")
    token = header.removeprefix("Bearer ").strip() if header.startswith("Bearer ") else ""
    if not token:
        raise HTTPException(401, "Sign in with a SpecLoom access token")
    bootstrap = os.environ.get("SPECLOOM_BOOTSTRAP_ADMIN_TOKEN")
    if bootstrap and secrets.compare_digest(token, bootstrap):
        if bootstrap_consumed():
            raise HTTPException(401, "The setup token has already been used. Sign in with your personal token.")
        if request.scope.get("path") not in BOOTSTRAP_PATHS:
            raise HTTPException(403, "The setup token can only be exchanged for a personal admin token "
                                     "(POST /auth/bootstrap).")
        return Principal(BOOTSTRAP_SUBJECT, frozenset({"admin"}), "token")
    with session_scope() as s:
        row = s.scalar(select(ApiToken).where(ApiToken.token_hash == hash_token(token)))
        if row is None or row.revoked_at is not None:
            raise HTTPException(401, "Invalid or revoked token")
        row.last_used_at = datetime.now(UTC)
        return Principal(row.subject, frozenset(row.roles or []), "token", row.tenant or "default")


def require(role: str):
    """FastAPI dependency factory: the caller must hold `role` (admin always passes)."""

    def dependency(request: Request) -> Principal:
        who = principal(request)
        if not who.has(role):
            raise HTTPException(403, f"This needs the '{role}' role")
        return who

    return dependency
