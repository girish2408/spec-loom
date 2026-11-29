"""Several companies on one SpecLoom install (SPECLOOM_TENANCY=multi).

Each tenant has its own projects and product folders (workspace/tenants/<slug>), sources folder, keys, lessons,
ledger, audit view, Org Profile and monthly budget. People belong to one tenant (their token, or their SSO email
domain); a platform admin (role `platform-admin`, or the bootstrap token) manages tenants and can see all of them.
With the default SPECLOOM_TENANCY=single everything is tenant 'default' and nothing changes.
"""

from __future__ import annotations

import os
import re
from collections.abc import Iterator
from contextlib import contextmanager
from contextvars import ContextVar
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from sqlalchemy import func, select

from .db import session_scope
from .models import Project, Run, Tenant

DEFAULT = "default"
SLUG = re.compile(r"^[a-z][a-z0-9-]{1,38}[a-z0-9]$")
RESERVED = {DEFAULT, "tenants", "platform", "admin", "api", "system"}
_current: ContextVar[str] = ContextVar("specloom_tenant", default=DEFAULT)


class TenancyError(ValueError):
    pass


def multi() -> bool:
    return os.environ.get("SPECLOOM_TENANCY", "single").lower() == "multi"


def current() -> str:
    return _current.get()


@contextmanager
def use(tenant: str) -> Iterator[None]:
    token = _current.set(tenant or DEFAULT)
    try:
        yield
    finally:
        _current.reset(token)


def scoped_root(root: Path, tenant: str | None = None) -> Path:
    """The tenant's own folder under a shared root (workspace or sources)."""
    t = tenant or current()
    return root if t == DEFAULT else root / "tenants" / t


# ---------------------------------------------------------------------------- tenants


def tenant_dict(t: Tenant, spent: float = 0.0) -> dict[str, Any]:
    return {"slug": t.slug, "name": t.name, "org_profile": t.org_profile, "monthly_budget_usd": t.monthly_budget_usd,
            "email_domains": t.email_domains or [], "created_by": t.created_by, "created_at": t.created_at.isoformat(),
            "spent_this_month_usd": round(spent, 2)}


def create(slug: str, name: str, actor: str, org_profile: str = "default", monthly_budget_usd: float | None = None,
           email_domains: list[str] | None = None) -> dict[str, Any]:
    if not SLUG.match(slug) or slug in RESERVED:
        raise TenancyError("Use 3-40 lower-case letters, digits or dashes, starting with a letter (not a reserved name)")
    with session_scope() as s:
        if s.get(Tenant, slug):
            raise TenancyError(f"Tenant {slug} already exists")
        row = Tenant(slug=slug, name=name, org_profile=org_profile, monthly_budget_usd=monthly_budget_usd,
                     email_domains=sorted({d.lower().lstrip("@") for d in email_domains or []}), created_by=actor)
        s.add(row)
        s.flush()
        return tenant_dict(row)


def get(slug: str) -> dict[str, Any] | None:
    if slug == DEFAULT:
        return {"slug": DEFAULT, "name": "Default", "org_profile": "default", "monthly_budget_usd": None,
                "email_domains": [], "spent_this_month_usd": round(month_spend(DEFAULT), 2)}
    with session_scope() as s:
        row = s.get(Tenant, slug)
        return tenant_dict(row, month_spend(slug)) if row else None


def listing() -> list[dict[str, Any]]:
    with session_scope() as s:
        rows = list(s.scalars(select(Tenant).order_by(Tenant.slug)))
        default = get(DEFAULT)
        return ([default] if default else []) + [tenant_dict(r, month_spend(r.slug)) for r in rows]


def for_email(email: str) -> str:
    domain = email.rsplit("@", 1)[-1].lower() if "@" in email else ""
    if not domain:
        return DEFAULT
    with session_scope() as s:
        for row in s.scalars(select(Tenant)):
            if domain in (row.email_domains or []):
                return row.slug
    return DEFAULT


# ---------------------------------------------------------------------------- budgets and ownership


def _month_start() -> datetime:
    now = datetime.now(UTC)
    return now.replace(day=1, hour=0, minute=0, second=0, microsecond=0)


def month_spend(tenant: str) -> float:
    with session_scope() as s:
        q = (select(func.coalesce(func.sum(Run.spent_usd), 0.0)).join(Project, Project.id == Run.project_id)
             .where(Project.tenant == tenant, Run.created_at >= _month_start()))
        return float(s.scalar(q) or 0.0)


def check_budget(tenant: str, new_budget: float) -> None:
    info = get(tenant) or {}
    cap = info.get("monthly_budget_usd")
    if cap is None:
        return
    spent = month_spend(tenant)
    if spent + new_budget > cap:
        raise TenancyError(f"This would exceed {info.get('name', tenant)}'s monthly budget: ${spent:.2f} spent + ${new_budget:.2f} "
                           f"for this run > ${cap:.2f}. Lower the run budget or ask the platform admin.")


def run_tenant(run_id: int) -> str | None:
    with session_scope() as s:
        run = s.get(Run, run_id)
        project = s.get(Project, run.project_id) if run else None
        return project.tenant if project else None


def product_tenant(product_path: str) -> str:
    with session_scope() as s:
        project = s.scalar(select(Project).where(Project.workspace_path == product_path).order_by(Project.id))
        return project.tenant if project else DEFAULT
