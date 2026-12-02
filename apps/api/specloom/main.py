"""SpecLoom HTTP API — the control plane (enterprise.md §1).

The API never runs tasks or product code and never holds model or cloud credentials. It validates requests,
enforces roles, writes commands for the worker and serves state.
"""

from __future__ import annotations

import asyncio
import json
import logging
import os
import re
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from datetime import UTC, datetime
from pathlib import Path
from typing import Literal

import httpx
from fastapi import Depends, FastAPI, HTTPException, Query, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import PlainTextResponse
from pydantic import BaseModel, Field, ValidationError
from sqlalchemy import func, select
from sse_starlette.sse import EventSourceResponse

from . import __version__, audit, governance, packs, service, tenancy, workspace
from .auth import Principal, auth_mode, hash_token, new_token, principal, require
from .config import get_settings
from .db import init_engine, session_scope
from .intake import Intake, review
from .models import ApiToken, Approval, Event, Node, Project, Run
from .portal import PortalMiddleware
from .worker import enqueue, run_worker

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s %(message)s")
log = logging.getLogger("specloom.api")


def embedded_worker() -> bool:
    return os.environ.get("SPECLOOM_EMBEDDED_WORKER", "1") == "1"


@asynccontextmanager
async def lifespan(_: FastAPI) -> AsyncIterator[None]:
    init_engine()
    auth_mode()  # fail fast on a bad setting
    from . import plugins

    plugins.load()
    stop = asyncio.Event()
    task = asyncio.create_task(run_worker(stop)) if embedded_worker() else None
    if task:
        log.warning("Embedded worker enabled: tasks run inside the API process (development mode)")
    yield
    stop.set()
    if task:
        await task


app = FastAPI(title="SpecLoom API", version=__version__, lifespan=lifespan)
app.add_middleware(
    CORSMiddleware,
    allow_origins=get_settings().cors_origins,
    allow_credentials=True,  # SSO session cookies when the portal and API share the proxy
    allow_methods=["GET", "POST", "PUT", "PATCH", "DELETE"],
    allow_headers=["Content-Type", "Authorization"],
)



class StripApiPrefix:
    """Behind the SSO proxy the API is reached at /api/...; serve the same routes there."""

    def __init__(self, inner) -> None:
        self.inner = inner

    async def __call__(self, scope, receive, send):
        if scope["type"] in ("http", "websocket") and scope.get("path", "").startswith("/api/"):
            scope = dict(scope)
            scope["path"] = scope["path"][4:]
            scope["raw_path"] = scope["path"].encode()
        await self.inner(scope, receive, send)


from .hardening import RateLimit, SecureHeaders  # noqa: E402

app.add_middleware(RateLimit)
app.add_middleware(SecureHeaders)
app.add_middleware(StripApiPrefix)
app.add_middleware(PortalMiddleware)  # outermost: bundled portal at /, API at /api (pip install)

viewer = require("viewer")
requester = require("requester")
admin = require("admin")
architect = require("architect")


def _run_access(role: str):
    """Role check plus tenant isolation for every /runs/{run_id} endpoint (tenancy.py)."""
    check = require(role)

    def dependency(request: Request) -> Principal:
        who = check(request)
        run_id = request.path_params.get("run_id")
        if run_id is not None and not who.can_see(tenancy.run_tenant(int(run_id))):
            raise HTTPException(404, "Run not found")
        return who

    return dependency


run_viewer = _run_access("viewer")
run_requester = _run_access("requester")


# ---------------------------------------------------------------- identity


@app.get("/health")
def health() -> dict[str, str]:
    return {"status": "ok", "version": __version__}


@app.get("/auth/me")
def me(request: Request) -> dict:
    who = principal(request)
    info = tenancy.get(who.tenant) if tenancy.multi() else None
    return {"subject": who.subject, "roles": sorted(who.roles), "mode": who.mode, "tenant": who.tenant,
            "tenant_name": (info or {}).get("name"), "tenancy": "multi" if tenancy.multi() else "single",
            "platform_admin": who.platform}


@app.get("/auth/oidc/config")
def oidc_config() -> dict:
    """Public: what the portal needs to start single sign-on (Authorization Code + PKCE). No secrets."""
    from . import oidc

    if auth_mode() != "oidc":
        raise HTTPException(404, "Single sign-on (OIDC) is not configured")
    try:
        return oidc.public_config()
    except (oidc.OidcError, httpx.HTTPError) as exc:
        raise HTTPException(503, f"Identity provider not reachable: {exc}") from exc


# ---------------------------------------------------------------- SCIM 2.0 (scim.py)


def _scim(request: Request, call):
    from fastapi.responses import JSONResponse

    from . import scim

    try:
        tenant = scim.authorize(request.headers.get("authorization", ""))
        result = call(tenant)
    except scim.ScimError as exc:
        return JSONResponse({"schemas": ["urn:ietf:params:scim:api:messages:2.0:Error"], "status": str(exc.status),
                             "detail": exc.detail}, status_code=exc.status, media_type="application/scim+json")
    if result is None:
        return JSONResponse(None, status_code=204)
    return JSONResponse(result, media_type="application/scim+json",
                        status_code=201 if request.method == "POST" else 200)


@app.get("/scim/v2/ServiceProviderConfig")
def scim_config(request: Request):
    from . import scim

    return _scim(request, lambda t: scim.SERVICE_PROVIDER_CONFIG)


@app.get("/scim/v2/Users")
def scim_users(request: Request, filter: str | None = None, startIndex: int = 1, count: int = 100):  # noqa: A002,N803
    from . import scim

    return _scim(request, lambda t: scim.list_users(t, filter, startIndex, min(count, 200)))


@app.post("/scim/v2/Users")
async def scim_user_create(request: Request):
    from . import scim

    body = await request.json()
    return _scim(request, lambda t: scim.create_user(t, body))


@app.get("/scim/v2/Users/{user_id}")
def scim_user_get(user_id: str, request: Request):
    from . import scim

    return _scim(request, lambda t: scim.get_user(t, user_id))


@app.put("/scim/v2/Users/{user_id}")
async def scim_user_put(user_id: str, request: Request):
    from . import scim

    body = await request.json()
    return _scim(request, lambda t: scim.replace_user(t, user_id, body))


@app.patch("/scim/v2/Users/{user_id}")
async def scim_user_patch(user_id: str, request: Request):
    from . import scim

    body = await request.json()
    return _scim(request, lambda t: scim.patch_user(t, user_id, body))


@app.delete("/scim/v2/Users/{user_id}")
def scim_user_delete(user_id: str, request: Request):
    from . import scim

    return _scim(request, lambda t: scim.delete_user(t, user_id))


@app.get("/scim/v2/Groups")
def scim_groups(request: Request, filter: str | None = None, startIndex: int = 1, count: int = 100):  # noqa: A002,N803
    from . import scim

    return _scim(request, lambda t: scim.list_groups(t, filter, startIndex, min(count, 200)))


@app.post("/scim/v2/Groups")
async def scim_group_create(request: Request):
    from . import scim

    body = await request.json()
    return _scim(request, lambda t: scim.create_group(t, body))


@app.patch("/scim/v2/Groups/{group_id}")
async def scim_group_patch(group_id: str, request: Request):
    from . import scim

    body = await request.json()
    return _scim(request, lambda t: scim.patch_group(t, group_id, body))


@app.delete("/scim/v2/Groups/{group_id}")
def scim_group_delete(group_id: str, request: Request):
    from . import scim

    return _scim(request, lambda t: scim.delete_group(t, group_id))


class BootstrapRequest(BaseModel):
    subject: str = Field(default="admin", min_length=2, max_length=200)


@app.post("/auth/bootstrap", status_code=201)
def bootstrap_exchange(body: BootstrapRequest, request: Request) -> dict:
    """Exchange the single-use setup token for a personal admin token (the setup token then stops working)."""
    from .auth import BOOTSTRAP_SUBJECT

    who = principal(request)
    if who.subject != BOOTSTRAP_SUBJECT:
        raise HTTPException(409, "Already signed in with a personal token")
    token = new_token()
    roles = ["admin", "platform-admin"] if tenancy.multi() else ["admin"]
    with session_scope() as s:
        row = ApiToken(name="first admin (from setup token)", subject=body.subject, roles=roles, tenant="default",
                       token_hash=hash_token(token), created_by=BOOTSTRAP_SUBJECT)
        s.add(row)
        s.flush()
        token_id = row.id
    audit.record(BOOTSTRAP_SUBJECT, "token.bootstrap", f"token:{token_id}", {"subject": body.subject})
    return {"id": token_id, "token": token, "note": "The setup token is now spent. Keep this one safe."}


class TokenRequest(BaseModel):
    name: str = Field(min_length=2, max_length=120)
    subject: str = Field(min_length=2, max_length=200)
    roles: list[str] = Field(min_length=1)
    tenant: str | None = Field(default=None, max_length=40)


@app.post("/auth/tokens", status_code=201)
def create_token(body: TokenRequest, who: Principal = Depends(admin)) -> dict:
    tenant = body.tenant or who.tenant
    if tenant != who.tenant and not who.platform:
        raise HTTPException(403, "Only a platform admin can create tokens for another organisation")
    if tenant != "default" and tenancy.get(tenant) is None:
        raise HTTPException(404, f"No organisation '{tenant}'")
    if "platform-admin" in body.roles and not who.platform:
        raise HTTPException(403, "Only a platform admin can grant platform-admin")
    token = new_token()
    with session_scope() as s:
        row = ApiToken(name=body.name, subject=body.subject, roles=sorted(set(body.roles)), tenant=tenant,
                       token_hash=hash_token(token), created_by=who.subject)
        s.add(row)
        s.flush()
        token_id = row.id
    audit.record(who.subject, "token.create", f"token:{token_id}", {"subject": body.subject, "roles": body.roles})
    return {"id": token_id, "token": token, "note": "Shown once. Store it in a password manager."}


@app.get("/auth/tokens")
def list_tokens(who: Principal = Depends(admin)) -> list[dict]:
    with session_scope() as s:
        rows = [t for t in s.scalars(select(ApiToken).order_by(ApiToken.id)) if who.can_see(t.tenant)]
        return [{"id": t.id, "name": t.name, "subject": t.subject, "roles": t.roles, "created_by": t.created_by,
                 "tenant": t.tenant,
                 "created_at": t.created_at.isoformat(),
                 "last_used_at": t.last_used_at.isoformat() if t.last_used_at else None,
                 "revoked": t.revoked_at is not None} for t in rows]


@app.post("/auth/tokens/{token_id}/revoke")
def revoke_token(token_id: int, who: Principal = Depends(admin)) -> dict:
    with session_scope() as s:
        row = s.get(ApiToken, token_id)
        if row is None:
            raise HTTPException(404, "Token not found")
        row.revoked_at = datetime.now(UTC)
    audit.record(who.subject, "token.revoke", f"token:{token_id}")
    return {"ok": True}


# ---------------------------------------------------------------- meta & packs


@app.get("/meta")
def meta(_: Principal = Depends(viewer)) -> dict:
    settings = get_settings()
    caps = service.capabilities()
    from . import plugins

    return {
        "version": __version__,
        "plugins": plugins.status(),
        "workspace_root": str(settings.workspace_root),
        "sources_root": str(settings.sources_root) if settings.sources_root else None,
        "max_parallel": settings.max_parallel,
        "auth_mode": auth_mode(),
        "embedded_worker": embedded_worker(),
        "worker_online": caps.get("worker_online", False),
        "workers_online": caps.get("workers_online", 1 if caps.get("worker_online") else 0),
        "tenancy": "multi" if tenancy.multi() else "single",
        "sandbox": caps.get("sandbox", {"mode": "unknown", "secure": False}),
        "webhook": caps.get("webhook", False),
        "harnesses": caps.get("harnesses", []),
        "clouds": caps.get("clouds", []),
    }


@app.get("/packs")
def list_packs(_: Principal = Depends(viewer)) -> dict:
    return {
        "stacks": packs.list_stacks(),
        "guardrails": packs.list_guardrails(),
        "org_profiles": packs.list_org_profiles(),
        "clouds": packs.list_clouds(),
    }


@app.get("/practices")
def list_practices(_: Principal = Depends(viewer)) -> dict:
    """Practice packs (enforced best practices), language packs, and the stack support matrix."""
    from . import practices, stackspec

    try:
        return {"practices": practices.summary(),
                "languages": sorted({v["id"] for v in stackspec.languages().values()}),
                "matrix": stackspec.matrix(packs.list_stacks())}
    except packs.PackError as exc:
        raise HTTPException(500, str(exc)) from exc


@app.get("/practices/{pack_id}")
def practice_detail(pack_id: str, _: Principal = Depends(viewer)) -> dict:
    from . import practices

    try:
        pack = practices.get(pack_id)
    except packs.PackError as exc:
        raise HTTPException(404, str(exc)) from exc
    return {**{k: v for k, v in pack.items() if not k.startswith("_")}, "steering": pack["_steering"],
            "checklist": pack["_checklist"]}


@app.get("/products/practices")
def product_practices(product: str, who: Principal = Depends(viewer)) -> dict:
    """The latest practice-conformance report of a product (written by the g.practices gate)."""
    from . import practices

    report = practices.read_report(Path(_product_of(product, who).workspace_path))
    if report is None:
        raise HTTPException(404, "No conformance report yet: it is written when the practices gate runs")
    return report


class StackDraftBody(BaseModel):
    id: str = Field(default="custom", pattern=r"^[a-z0-9][a-z0-9-]{1,40}$")
    description: str = Field(default="", max_length=4000)
    source_path: str | None = Field(default=None, max_length=120, pattern=r"^[A-Za-z0-9][A-Za-z0-9._-]*$")


@app.post("/stacks/draft")
def stack_draft(body: StackDraftBody, who: Principal = Depends(admin)) -> dict:
    """Bring your own stack: a draft stack pack (tier experimental) from a description or a repo, validated."""
    from . import stackspec

    repo = None
    if body.source_path:
        sources = get_settings().sources_root
        if sources is None:
            raise HTTPException(422, "No sources folder is configured (SPECLOOM_SOURCES_ROOT)")
        root = os.path.realpath(str(sources))
        name = body.source_path
        if not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9._-]*", name) or ".." in name:
            raise HTTPException(422, "source_path must be one folder name under the sources root")
        full = os.path.realpath(os.path.join(root, name))
        if not full.startswith(root + os.sep) or not os.path.isdir(full):
            raise HTTPException(404, "Source folder not found")
        repo = Path(full)
    if not body.description.strip() and repo is None:
        raise HTTPException(422, "Describe the stack or point at a source folder")
    audit.record(who.subject, "stack.draft", body.id)
    return stackspec.draft(body.description, repo, body.id)


@app.get("/playbooks")
def list_playbooks(org: str = "default", _: Principal = Depends(viewer)) -> dict:
    """The markdown that drives every task: playbooks, templates, roles and review guides (with org overlay)."""
    from . import playbooks

    try:
        return playbooks.catalogue(packs.get_org_profile(org))
    except (packs.PackError, playbooks.PlaybookError) as exc:
        raise HTTPException(404, str(exc)) from exc


@app.get("/packs/guardrails/{pack_id}")
def guardrail_detail(pack_id: str, _: Principal = Depends(viewer)) -> dict:
    try:
        return packs.get_guardrails(pack_id)
    except packs.PackError as exc:
        raise HTTPException(404, str(exc)) from exc


@app.get("/workspace")
def workspace_listing(who: Principal = Depends(viewer)) -> dict:
    with tenancy.use(who.tenant):
        return {"products": workspace.list_products(), "sources": workspace.list_sources()}


# ---------------------------------------------------------------- intake & projects


def _validation_message(exc: ValidationError) -> str:
    return "; ".join(str(e.get("msg", "")).removeprefix("Value error, ") for e in exc.errors())


@app.post("/intake/review")
async def intake_review(request: Request, who: Principal = Depends(requester)) -> dict:
    try:
        intake = Intake.model_validate(await request.json())
    except ValidationError as exc:
        raise HTTPException(422, _validation_message(exc)) from exc
    result = review(intake)
    lessons = governance.lessons_for(intake.org_profile, intake.stack, intake.deploy_target, who.tenant)
    result["lessons"] = [{"ref": x["ref"], "title": x["title"], "playbooks": x["playbooks"]} for x in lessons]
    return result


@app.post("/projects", status_code=201)
async def create_project(request: Request, who: Principal = Depends(requester)) -> dict:
    try:
        intake = Intake.model_validate(await request.json())
    except ValidationError as exc:
        raise HTTPException(422, _validation_message(exc)) from exc
    try:
        return await asyncio.to_thread(service.create_project, intake, who.subject, who.tenant)
    except service.ServiceError as exc:
        raise HTTPException(400, str(exc)) from exc


@app.get("/projects")
def projects(who: Principal = Depends(viewer)) -> list[dict]:
    with session_scope() as s:
        out = []
        for p in s.scalars(select(Project).order_by(Project.id.desc())):
            if tenancy.multi() and p.tenant != who.tenant:  # platform admins see their own tenant here too
                continue
            runs = list(s.scalars(select(Run).where(Run.project_id == p.id).order_by(Run.id.desc())))
            out.append({**service.project_dict(p), "runs": [service.run_dict(r) for r in runs]})
        return out


# ---------------------------------------------------------------- runs


@app.get("/runs/{run_id}")
def run_detail(run_id: int, _: Principal = Depends(run_viewer)) -> dict:
    detail = service.get_run_detail(run_id)
    if detail is None:
        raise HTTPException(404, "Run not found")
    return detail


class RunAction(BaseModel):
    action: Literal["start", "pause", "resume", "cancel"]


@app.post("/runs/{run_id}/actions")
def run_action(run_id: int, body: RunAction, who: Principal = Depends(run_requester)) -> dict:
    detail = service.get_run_detail(run_id)
    if detail is None:
        raise HTTPException(404, "Run not found")
    status, active = detail["run"]["status"], detail["run"]["active"]
    if body.action == "start" and status != "draft":
        raise HTTPException(409, f"Run is {status}; use resume")
    if body.action == "resume" and status not in ("paused", "failed", "interrupted", "cancelled"):
        raise HTTPException(409, f"Run is {status}; nothing to resume")
    if body.action == "pause" and not active:
        raise HTTPException(409, "Run is not active")
    if body.action == "cancel" and status in ("passed", "failed", "cancelled"):
        raise HTTPException(409, f"Run is already {status}")
    enqueue(run_id, body.action, who.subject)
    audit.record(who.subject, f"run.{body.action}", f"run:{run_id}")
    return {"ok": True, "queued": True}


class BudgetChange(BaseModel):
    budget_usd: float = Field(gt=0, le=100_000)
    reason: str = Field(default="", max_length=500)


@app.post("/runs/{run_id}/budget")
def change_budget(run_id: int, body: BudgetChange, who: Principal = Depends(run_requester)) -> dict:
    """Raise (or lower) a run's AI budget. Recorded as a ledger Decision; never below what is already spent."""
    from . import governance
    from .models import Run as RunModel

    with session_scope() as s:
        run = s.get(RunModel, run_id)
        project = s.get(Project, run.project_id) if run else None
        if run is None or project is None or not who.can_see(project.tenant):
            raise HTTPException(404, "Run not found")
        spent = float(run.spent_usd or 0)
        if body.budget_usd < spent:
            raise HTTPException(422, f"The budget cannot be lower than what is already spent (${spent:.2f})")
        old = float(run.budget_usd)
        run.budget_usd = round(body.budget_usd, 2)
        product = project.workspace_path
    reason = body.reason.strip() or "not given"
    governance.append(Path(product), "decision", f"Run {run_id} budget ${old:.2f} → ${body.budget_usd:.2f}",
                      status="accepted", actor=who.subject, run_id=run_id,
                      detail={"from": old, "to": body.budget_usd, "spent": spent, "reason": reason})
    audit.record(who.subject, "run.budget", f"run:{run_id}", {"from": old, "to": body.budget_usd, "reason": reason})
    return {"ok": True, "budget_usd": round(body.budget_usd, 2), "spent_usd": spent,
            "note": "Press Resume to retry tasks that stopped on the budget."}


class NodeAction(BaseModel):
    action: Literal["start", "skip", "defer", "resolve", "confirm", "reopen"]
    reason: str = Field(default="", max_length=2000)
    force: bool = False
    outcome: Literal["resolved", "failed", "deferred"] = "resolved"
    confirm: list[str] = Field(default_factory=list, max_length=50)


@app.post("/runs/{run_id}/nodes/{key}/actions")
def node_action(run_id: int, key: str, body: NodeAction, who: Principal = Depends(run_requester)) -> dict:
    """Control one task. Unmet dependencies are refused (409) unless forced; forcing writes a ledger Deviation."""
    from . import control

    if body.force and not who.has("architect"):
        raise HTTPException(403, "Only an architect or admin can force past unmet dependencies")
    try:
        result = control.act(run_id, key, body.action, who.subject, body.reason, body.force, body.outcome,
                             body.confirm)
    except KeyError as exc:
        raise HTTPException(404, "Task not found") from exc
    except control.Refused as exc:
        raise HTTPException(409, {"message": str(exc), "unmet": exc.unmet}) from exc
    audit.record(who.subject, f"node.{body.action}", f"run:{run_id}/{key}",
                 {"force": body.force, "reason": body.reason})
    enqueue(run_id, "wake", who.subject)
    return result


class AdminGrant(BaseModel):
    reason: str = Field(min_length=10, max_length=2000)


@app.post("/runs/{run_id}/nodes/{key}/admin-identity")
def grant_admin_identity(run_id: int, key: str, body: AdminGrant, who: Principal = Depends(architect)) -> dict:
    """Let one task use the admin identity (ADMIN_* credentials). Written to the ledger as an approved Decision."""
    from . import identity

    detail = service.get_run_detail(run_id)
    if detail is None or not who.can_see(tenancy.run_tenant(run_id)):
        raise HTTPException(404, "Run not found")
    if not any(n["key"] == key for n in detail["nodes"]):
        raise HTTPException(404, "Task not found")
    ref = identity.grant_admin(detail["project"]["workspace_path"], run_id, key, who.subject, body.reason)
    audit.record(who.subject, "identity.admin_granted", f"run:{run_id}/{key}", {"reason": body.reason, "ref": ref})
    return {"ref": ref}


class SliceRequest(BaseModel):
    stories: list[str] = Field(min_length=1, max_length=200)
    reason: str = Field(min_length=3, max_length=2000)


@app.post("/runs/{run_id}/slice")
def slice_run(run_id: int, body: SliceRequest, who: Principal = Depends(run_requester)) -> dict:
    """Release slicing: build only these stories in this release; the rest are deferred (ledger Deviation)."""
    from . import control

    try:
        result = control.slice_release(run_id, body.stories, who.subject, body.reason)
    except KeyError as exc:
        raise HTTPException(404, "Run not found") from exc
    except control.Refused as exc:
        raise HTTPException(409, str(exc)) from exc
    audit.record(who.subject, "run.slice", f"run:{run_id}", {"stories": body.stories})
    enqueue(run_id, "wake", who.subject)
    return result


@app.get("/runs/{run_id}/evidence")
def run_evidence(run_id: int, who: Principal = Depends(run_viewer)) -> dict:
    """Per task: commit, number of fingerprinted inputs/outputs, playbook version; and stale tasks."""
    from . import evidence

    detail = service.get_run_detail(run_id)
    if detail is None:
        raise HTTPException(404, "Run not found")
    return evidence.report(run_id, Path(detail["project"]["workspace_path"]))


@app.get("/runs/{run_id}/metrics")
def run_metrics(run_id: int, who: Principal = Depends(run_viewer)) -> dict:
    """Agent, human and waiting time; feature time per story; estimate vs actual; escalations."""
    from . import metrics

    try:
        m = metrics.compute(run_id)
    except KeyError as exc:
        raise HTTPException(404, "Run not found") from exc
    return {**m, "escalations": metrics.escalations(m)}


@app.get("/runs/{run_id}/plan")
def run_plan(run_id: int, who: Principal = Depends(run_viewer)) -> dict:
    """Waves, critical path and slack per task (estimate_h)."""
    from . import control

    try:
        return control.plan(run_id)
    except KeyError as exc:
        raise HTTPException(404, "Run not found") from exc


class IncomingBody(BaseModel):
    text: str = Field(min_length=3, max_length=20000)
    source: str = Field(default="portal", max_length=40)
    product_path: str | None = Field(default=None, max_length=500)


class IncomingRoute(BaseModel):
    status: Literal["routed", "rejected", "answered", "new"]
    routed_to: str | None = Field(default=None, max_length=80)
    kind: Literal["feature", "bug", "change", "infra", "ops", "security", "question"] | None = None


@app.post("/incoming", status_code=201)
def incoming_log(body: IncomingBody, who: Principal = Depends(requester)) -> dict:
    """Log and classify a request before it becomes work (rules, not a model: the reasons are shown)."""
    from . import incoming

    row = incoming.log(body.text, who.subject, who.tenant, body.source, body.product_path)
    audit.record(who.subject, "incoming.log", f"incoming:{row['id']}", {"kind": row["kind"]})
    return row


@app.get("/incoming")
def incoming_list(status: str | None = None, who: Principal = Depends(viewer)) -> list[dict]:
    from . import incoming

    return incoming.listing(who.tenant, status)


@app.post("/incoming/{request_id}")
def incoming_route(request_id: int, body: IncomingRoute, who: Principal = Depends(architect)) -> dict:
    from . import incoming

    try:
        row = incoming.route(request_id, who.tenant, body.status, body.routed_to, body.kind)
    except KeyError as exc:
        raise HTTPException(404, "Request not found") from exc
    audit.record(who.subject, f"incoming.{body.status}", f"incoming:{request_id}", {"to": body.routed_to})
    return row


class ProgrammeBody(BaseModel):
    name: str = Field(pattern=r"^[a-z0-9-]{2,80}$")
    repos: list[dict] = Field(min_length=1, max_length=200)
    uses: list[dict] = Field(default_factory=list, max_length=2000)


@app.post("/programmes", status_code=201)
def programme_save(body: ProgrammeBody, who: Principal = Depends(architect)) -> dict:
    """A multi-repo programme: its repositories and the operations each one calls on the others."""
    from . import programmes

    try:
        saved = programmes.save(body.model_dump())
    except programmes.ProgrammeError as exc:
        raise HTTPException(422, str(exc)) from exc
    audit.record(who.subject, "programme.save", f"programme:{body.name}")
    return saved


@app.get("/programmes")
def programme_list(who: Principal = Depends(viewer)) -> list[dict]:
    from . import programmes

    return programmes.listing()


@app.post("/programmes/{name}/sync")
def programme_sync(name: str, who: Principal = Depends(architect)) -> dict:
    from . import programmes

    try:
        return programmes.sync(name)
    except programmes.ProgrammeError as exc:
        raise HTTPException(404, str(exc)) from exc


@app.get("/programmes/{name}/check")
def programme_check(name: str, who: Principal = Depends(viewer)) -> dict:
    """Every operation a consumer relies on still exists in its provider's contract."""
    from . import programmes

    try:
        manifest = programmes.load(name)
        problems = programmes.check(manifest, programmes.contracts_on_disk(name))
    except programmes.ProgrammeError as exc:
        raise HTTPException(404, str(exc)) from exc
    return {"ok": not problems, "problems": problems, "order": programmes.order(manifest)}


@app.get("/programmes/{name}/impact")
def programme_impact(name: str, repo: str, ops: str = "", who: Principal = Depends(viewer)) -> dict:
    """Which repos must change (and in which order) when `repo` changes these operations."""
    from . import programmes

    try:
        return programmes.impact(programmes.load(name), repo, [o for o in ops.split(",") if o])
    except programmes.ProgrammeError as exc:
        raise HTTPException(404, str(exc)) from exc


class OpsRequest(BaseModel):
    op: Literal["rollback", "destroy"]
    environment: str = Field(min_length=1, max_length=40, pattern=r"^[a-z0-9-]+$")
    tag: str | None = Field(default=None, max_length=60, pattern=r"^v[0-9][\w.\-]*$")


@app.post("/runs/{run_id}/ops", status_code=201)
def run_ops(run_id: int, body: OpsRequest, request: Request) -> dict:
    who = principal(request)
    if not who.can_see(tenancy.run_tenant(run_id)):
        raise HTTPException(404, "Run not found")
    if not who.has("release-manager"):
        raise HTTPException(403, "Rollback and destroy need the 'release-manager' or 'admin' role")
    try:
        result = service.create_ops_run(run_id, body.op, body.environment, body.tag, who.subject)
    except service.ServiceError as exc:
        raise HTTPException(400, str(exc)) from exc
    enqueue(result["run_id"], "start", who.subject)
    return result


@app.get("/runs/{run_id}/dot", response_class=PlainTextResponse)
def run_dot(run_id: int, _: Principal = Depends(run_viewer)) -> str:
    with session_scope() as s:
        run = s.get(Run, run_id)
        if run is None:
            raise HTTPException(404, "Run not found")
        return run.dot


@app.get("/runs/{run_id}/events/list")
def events_list(run_id: int, after: int = 0, limit: int = Query(500, le=2000),
                _: Principal = Depends(run_viewer)) -> list[dict]:
    return _events(run_id, after, limit)


def _events(run_id: int, after: int, limit: int = 500) -> list[dict]:
    with session_scope() as s:
        rows = s.scalars(
            select(Event).where(Event.run_id == run_id, Event.seq > after).order_by(Event.seq).limit(limit)
        )
        return [
            {"seq": e.seq, "node_key": e.node_key, "level": e.level, "message": e.message,
             "created_at": e.created_at.isoformat()}
            for e in rows
        ]


@app.get("/runs/{run_id}/events")
async def events_stream(run_id: int, request: Request, after: int = 0,
                        _: Principal = Depends(run_viewer)) -> EventSourceResponse:
    async def gen():
        last = after
        idle = 0
        while not await request.is_disconnected():
            batch = await asyncio.to_thread(_events, run_id, last, 200)
            for ev in batch:
                last = ev["seq"]
                yield {"event": "log", "id": str(ev["seq"]), "data": json.dumps(ev, ensure_ascii=False)}
            idle = 0 if batch else idle + 1
            if idle and idle % 20 == 0:
                yield {"event": "ping", "data": "{}"}
            await asyncio.sleep(0.7)

    return EventSourceResponse(gen())


@app.get("/runs/{run_id}/files")
def run_files(run_id: int, _: Principal = Depends(run_viewer)) -> dict:
    path = _product_path(run_id)
    return {"workspace_path": str(path), "files": workspace.list_spec_files(path)}


@app.get("/runs/{run_id}/file", response_class=PlainTextResponse)
def run_file(run_id: int, path: str, _: Principal = Depends(run_viewer)) -> str:
    try:
        return workspace.read_product_file(_product_path(run_id), path)
    except workspace.WorkspaceError as exc:
        raise HTTPException(404, str(exc)) from exc


@app.get("/runs/{run_id}/deployment")
def run_deployment(run_id: int, _: Principal = Depends(run_viewer)) -> dict:
    from .runner.gates import output_urls, read_outputs

    product = _product_path(run_id)
    folder = product / "deploy"
    envs: dict[str, dict] = {}
    if folder.exists():
        for child in sorted(p for p in folder.iterdir() if p.is_dir()):
            outputs = read_outputs(product, child.name)
            if outputs:
                envs[child.name] = {"urls": output_urls(outputs), "resources": outputs.get("resources", []),
                                    "mobile_builds": outputs.get("mobile_builds", []),
                                    "release": outputs.get("release"), "destroyed": bool(outputs.get("destroyed")),
                                    "simulated": bool(outputs.get("simulated"))}
    tags = workspace.git(product, "tag", "--list", "v*", "--sort=-creatordate", check=False).stdout.split()
    return {"deployed": bool(envs), "environments": envs, "releases": tags}


def _product_path(run_id: int) -> Path:
    with session_scope() as s:
        run = s.get(Run, run_id)
        if run is None:
            raise HTTPException(404, "Run not found")
        project = s.get(Project, run.project_id)
        if project is None:  # explicit: asserts vanish under python -O
            raise RuntimeError("internal invariant failed: project is not None")
        return Path(project.workspace_path)


# ---------------------------------------------------------------- approvals (reviews over time)


class Decision(BaseModel):
    decision: Literal["approved", "changes_requested", "rejected"]
    comment: str | None = Field(default=None, max_length=8000)


@app.post("/approvals/{approval_id}")
def decide(approval_id: int, body: Decision, request: Request) -> dict:
    from . import approvals

    who = principal(request)
    try:
        result = approvals.decide(approval_id, body.decision, body.comment, who)
    except approvals.Refusal as exc:
        raise HTTPException(exc.status, str(exc)) from exc
    enqueue(result["run_id"], "wake", who.subject)
    return {"ok": True}


@app.post("/integrations/slack/actions")
async def slack_actions(request: Request) -> dict:
    """Slack button clicks. Signed by Slack; the clicking user must hold the approver role (same rules as the portal)."""
    from . import approvals, chat, scim
    from .auth import roles_for_identity

    body = await request.body()
    try:
        chat.verify_slack({k.lower(): v for k, v in request.headers.items()}, body)
        verb, approval_id, user_id = chat.parse_action(body)
        if verb != "approve":
            return {"text": "Open the approval in SpecLoom to request changes (a comment is required)."}
        email = await asyncio.to_thread(chat.slack_user_email, user_id)
    except PermissionError as exc:
        raise HTTPException(401, str(exc)) from exc
    active, groups = scim.status_for(email)
    if active is False:
        raise HTTPException(401, "This account was deactivated by your identity provider")
    who = Principal(email, roles_for_identity(email, groups), "slack",
                    (tenancy.for_email(email) or "default") if tenancy.multi() else "default")
    try:
        result = approvals.decide(approval_id, "approved", None, who, via="slack")
    except approvals.Refusal as exc:
        reason = {403: "you are not allowed to decide it (approver role or segregation of duties)",
                  404: "it no longer exists", 409: "it was already decided"}.get(exc.status, "open it in the portal")
        return {"replace_original": False, "text": f"Not approved: {reason}."}
    enqueue(result["run_id"], "wake", email)
    return {"replace_original": True, "text": f"Approved by {email} in Slack."}


class WebhookBody(BaseModel):
    url: str = Field(min_length=10, max_length=500)
    events: list[str] = Field(default_factory=list, max_length=20)


@app.post("/webhooks", status_code=201)
def webhook_create(body: WebhookBody, who: Principal = Depends(admin)) -> dict:
    """Subscribe a URL to events; payloads are signed with X-SpecLoom-Signature (secret shown once)."""
    from . import integrations

    try:
        row = integrations.subscribe(body.url, body.events, who.subject, who.tenant,
                                     service.capabilities().get("secret_public_key"))
    except ValueError as exc:
        raise HTTPException(422, str(exc)) from exc
    audit.record(who.subject, "webhook.create", f"webhook:{row['id']}", {"url": body.url, "events": body.events})
    return row


@app.get("/webhooks")
def webhook_list(who: Principal = Depends(admin)) -> list[dict]:
    from .models import WebhookSubscription

    with session_scope() as s:
        return [{"id": w.id, "url": w.url, "events": w.events, "active": w.active, "last_status": w.last_status}
                for w in s.scalars(select(WebhookSubscription).where(WebhookSubscription.tenant == who.tenant))]


@app.post("/webhooks/{webhook_id}/disable")
def webhook_disable(webhook_id: int, who: Principal = Depends(admin)) -> dict:
    from .models import WebhookSubscription

    with session_scope() as s:
        row = s.get(WebhookSubscription, webhook_id)
        if row is None or row.tenant != who.tenant:
            raise HTTPException(404, "Webhook not found")
        row.active = False
    audit.record(who.subject, "webhook.disable", f"webhook:{webhook_id}")
    return {"ok": True}


@app.get("/integrations/links")
def integration_links(prefix: str = "", who: Principal = Depends(viewer)) -> list[dict]:
    """Where each CR / dependency lives in Jira, Azure Boards or ServiceNow."""
    from . import integrations

    return integrations.links(who.tenant, prefix)


@app.get("/audit/export")
def audit_export(since_id: int = 0, format: str = "jsonl", who: Principal = Depends(admin)):  # noqa: A002
    """Audit entries after `since_id`, as JSON lines or CEF, for a SIEM that pulls."""
    from . import siem

    if format not in ("jsonl", "cef"):
        raise HTTPException(422, "format is jsonl or cef")
    events = siem.export(since_id, tenant=None if who.platform else who.tenant)
    lines = [siem.to_cef(e) if format == "cef" else json.dumps(e) for e in events]
    audit.record(who.subject, "audit.export", f"since:{since_id}", {"count": len(events), "format": format})
    return PlainTextResponse("\n".join(lines) + ("\n" if lines else ""), media_type="text/plain")


@app.get("/chargeback")
def chargeback(month: str, format: str = "json", who: Principal = Depends(admin)):  # noqa: A002
    """Spend per organisation, cost centre, project and harness for one month (YYYY-MM); format json or csv."""
    from . import chargeback as cb

    try:
        rows = cb.report(month, None if who.platform else who.tenant)
    except ValueError as exc:
        raise HTTPException(422, "month is YYYY-MM") from exc
    if format == "csv":
        return PlainTextResponse(cb.to_csv(rows), media_type="text/csv")
    return {"month": month, "rows": rows, "total_usd": round(sum(r["spent_usd"] for r in rows), 2)}


# ---------------------------------------------------------------- trust in output (trust.py)


def _product_of(product: str, who: Principal) -> Project:
    with session_scope() as s:
        row = s.scalar(select(Project).where(Project.workspace_path == product).order_by(Project.id.desc()).limit(1))
        if row is None or not who.can_see(row.tenant):
            raise HTTPException(404, "Product not found")
        s.expunge(row)
        return row


@app.get("/runs/{run_id}/replay")
def run_replay(run_id: int, who: Principal = Depends(run_viewer)) -> dict:
    """Everything needed to explain a run afterwards: per task the model, prompt hash, playbook version, evidence."""
    from . import trust

    try:
        return trust.replay(run_id)
    except KeyError as exc:
        raise HTTPException(404, "Run not found") from exc


@app.get("/runs/{run_id}/prompts")
def run_prompts(run_id: int, who: Principal = Depends(admin)) -> list[dict]:
    """The redacted prompts and answers of every task (admins only)."""
    from . import promptlog

    if not who.can_see(tenancy.run_tenant(run_id)):
        raise HTTPException(404, "Run not found")
    audit.record(who.subject, "prompts.read", f"run:{run_id}")
    return promptlog.for_run(run_id)


@app.post("/runs/{run_id}/rerun", status_code=201)
def run_rerun(run_id: int, who: Principal = Depends(run_requester)) -> dict:
    """A new run from the same request, compiled with today's framework (the replay shows both versions)."""
    from .intake import Intake

    detail = service.get_run_detail(run_id)
    if detail is None:
        raise HTTPException(404, "Run not found")
    with session_scope() as s:
        project = s.get(Project, detail["project"]["id"])
        data = dict(project.intake or {}) if project else {}
    fields = {k: v for k, v in data.items() if k in Intake.model_fields and not k.startswith("_")}
    fields["name"] = f"{fields.get('name', 'Rerun')} (rerun of {run_id})"[:120]
    try:
        created = service.create_project(Intake(**fields), actor=who.subject, tenant=who.tenant)
    except service.ServiceError as exc:
        raise HTTPException(422, str(exc)) from exc
    audit.record(who.subject, "run.rerun", f"run:{run_id}", {"new_run": created["run_id"]})
    return created


@app.get("/products/upgrade")
def product_upgrade(product: str, who: Principal = Depends(viewer)) -> dict:
    """What changed in the framework since this product was stamped, and what to do about work in flight."""
    from . import trust

    p = _product_of(product, who)
    return trust.upgrade(Path(p.workspace_path), p.org_profile, p.guardrails, p.stack)


@app.get("/quality")
def product_quality(product: str, who: Principal = Depends(viewer)) -> dict:
    """Defect escape rate, human rework rate, code-quality score, issues caught by review."""
    from . import trust

    return trust.quality(_product_of(product, who).workspace_path)


# ---------------------------------------------------------------- delivery leaders (delivery.py)


@app.get("/portfolio")
def portfolio(who: Principal = Depends(viewer)) -> dict:
    """Every product with DORA metrics (90 days) and cost."""
    from . import delivery

    return delivery.portfolio(None if who.platform else who.tenant)


@app.get("/delivery/board")
def delivery_board(product: str, who: Principal = Depends(viewer)) -> dict:
    from . import delivery

    return delivery.board(_product_of(product, who).workspace_path)


@app.post("/estimate")
def estimate(body: dict, who: Principal = Depends(requester)) -> dict:
    """Estimate a request without creating anything: tasks, critical path, calendar days, AI cost range (for bids)."""
    from types import SimpleNamespace

    from . import delivery
    from .graph import compile_graph
    from .intake import Intake

    try:
        intake = Intake(**{**body, "harness": "simulated"})
        nodes = compile_graph(intake, packs.get_stack(intake.stack), packs.get_org_profile(intake.org_profile),
                              guardrails=packs.get_guardrails(intake.guardrails), cloud=packs.get_cloud(
                                  intake.deploy_target))
    except (ValueError, packs.PackError) as exc:
        raise HTTPException(422, str(exc)) from exc
    rows = [SimpleNamespace(key=n.key, wave=n.wave, handler=n.handler, tier=n.tier, status="pending",
                            depends_on=n.depends_on, owns=n.owns, params=n.params, required=n.required) for n in nodes]
    return {"name": intake.name, **delivery.estimate(rows)}


class ArtifactEdit(BaseModel):
    path: str = Field(min_length=5, max_length=300)
    content: str = Field(max_length=500_000)


@app.post("/runs/{run_id}/artifact")
def edit_artifact(run_id: int, body: ArtifactEdit, who: Principal = Depends(run_requester)) -> dict:
    """Edit a spec file in the portal; only tasks whose inputs changed (and their dependents) re-run."""
    from . import delivery

    try:
        result = delivery.edit_artifact(run_id, body.path, body.content, who.subject)
    except KeyError as exc:
        raise HTTPException(404, "Run not found") from exc
    except PermissionError as exc:
        raise HTTPException(409, str(exc)) from exc
    audit.record(who.subject, "artifact.edit", f"run:{run_id}", {"path": body.path, "reopened": result["reopened"]})
    if result["reopened"]:
        enqueue(run_id, "resume", who.subject)
    return result


@app.get("/runs/{run_id}/signoff.docx")
def signoff(run_id: int, who: Principal = Depends(run_viewer)):
    """Client sign-off pack (Word): scope + traceability, test evidence, security, approvals, open items."""
    from fastapi.responses import Response

    from . import delivery

    try:
        data = delivery.signoff_docx(run_id)
    except KeyError as exc:
        raise HTTPException(404, "Run not found") from exc
    audit.record(who.subject, "signoff.export", f"run:{run_id}")
    return Response(data, media_type="application/vnd.openxmlformats-officedocument.wordprocessingml.document",
                    headers={"Content-Disposition": f'attachment; filename="signoff-run-{run_id}.docx"'})


class DelegationBody(BaseModel):
    to_subject: str = Field(min_length=3, max_length=200)
    role: str = Field(min_length=3, max_length=40)
    until: datetime
    reason: str = Field(default="", max_length=1000)


@app.post("/delegations", status_code=201)
def delegate(body: DelegationBody, who: Principal = Depends(viewer)) -> dict:
    """Hand one of your approver roles to someone else until a date (holiday cover). Audited."""
    from .models import Delegation

    if not who.has(body.role) or body.role == "admin":
        raise HTTPException(403, f"You can only delegate a role you hold (not admin): {body.role}")
    until = body.until if body.until.tzinfo else body.until.replace(tzinfo=UTC)
    if until <= datetime.now(UTC) or (until - datetime.now(UTC)).days > 90:
        raise HTTPException(422, "A delegation ends in the future and lasts at most 90 days")
    with session_scope() as s:
        row = Delegation(tenant=who.tenant, from_subject=who.subject, to_subject=body.to_subject.lower(),
                         role=body.role, until=until, reason=body.reason)
        s.add(row)
        s.flush()
        rid = row.id
    audit.record(who.subject, "delegation.create", f"delegation:{rid}", body.model_dump(mode="json"))
    return {"id": rid}


# ---------------------------------------------------------------- keys (secrets_store.py)


class KeyIn(BaseModel):
    value: str = Field(min_length=1, max_length=20000)


@app.get("/settings/keys")
def list_keys(who: Principal = Depends(admin)) -> dict:
    from . import secrets_store

    caps = service.capabilities()
    return {"stored": secrets_store.listing(who.tenant), "tenant": who.tenant, "allowed": secrets_store.allowed_names(),
            "can_store": bool(caps.get("secret_public_key")),
            "note": None if caps.get("secret_public_key") else
            "The worker has no SPECLOOM_SECRET_KEY (or is offline), so keys cannot be stored yet."}


@app.put("/settings/keys/{name}")
def put_key(name: str, body: KeyIn, who: Principal = Depends(admin)) -> dict:
    from . import secrets_store

    public = service.capabilities().get("secret_public_key")
    if not public:
        raise HTTPException(409, "The worker cannot receive keys yet (no SPECLOOM_SECRET_KEY, or offline)")
    try:
        secrets_store.put(name, body.value, who.subject, public, who.tenant)
    except secrets_store.SecretError as exc:
        raise HTTPException(400, str(exc)) from exc
    if embedded_worker():
        secrets_store.load_into_env()
    audit.record(who.subject, "key.set", name, {})
    return {"ok": True, "name": name}


@app.delete("/settings/keys/{name}")
def delete_key(name: str, who: Principal = Depends(admin)) -> dict:
    from . import secrets_store

    if not secrets_store.delete(name, who.tenant):
        raise HTTPException(404, "No such key")
    if embedded_worker():
        secrets_store.load_into_env()
    audit.record(who.subject, "key.delete", name, {})
    return {"ok": True}


# ---------------------------------------------------------------- governance (governance.md)


def _ledger_product(product: str, who: Principal) -> str:
    scope = who.tenant if tenancy.multi() else None
    match = next((p for p in governance.products(scope) if product in (p["folder"], p["product_path"])), None)
    if match is None:
        raise HTTPException(404, f"No ledger for product '{product}'")
    return match["product_path"]


@app.get("/governance/products")
def governance_products(who: Principal = Depends(viewer)) -> list[dict]:
    scope = who.tenant if tenancy.multi() else None
    return [{k: v for k, v in p.items() if k != "product_path"} | {"product": p["folder"]}
            for p in governance.products(scope)]


@app.get("/governance/ledger")
def governance_ledger(product: str, who: Principal = Depends(viewer)) -> dict:
    path = _ledger_product(product, who)
    return {"product": Path(path).name, "verify": governance.verify(path), "entries": governance.entries(path),
            "change_requests": governance.change_requests(path)}


class ChangeRequestIn(BaseModel):
    title: str = Field(min_length=3, max_length=200)
    description: str = Field(min_length=10, max_length=4000)
    change_type: Literal["bug", "feature"] = "feature"


@app.post("/runs/{run_id}/change-requests", status_code=201)
def raise_change_request(run_id: int, body: ChangeRequestIn, who: Principal = Depends(run_requester)) -> dict:
    try:
        return service.raise_change_request(run_id, body.title, body.description, body.change_type, who.subject)
    except service.ServiceError as exc:
        raise HTTPException(404, str(exc)) from exc


@app.get("/lessons")
def lessons(org: str | None = None, status: str | None = None, who: Principal = Depends(viewer)) -> list[dict]:
    return governance.list_lessons(org, status, who.tenant)


@app.get("/lessons/export", response_class=PlainTextResponse)
def lessons_export(org: str | None = None, who: Principal = Depends(viewer)) -> str:
    return governance.export_markdown(org, who.tenant)


class LessonIn(BaseModel):
    title: str = Field(min_length=5, max_length=300)
    guidance: str = Field(min_length=10, max_length=4000)
    playbooks: list[str] = Field(min_length=1, max_length=20)
    org_profile: str = "default"


class LessonPatch(BaseModel):
    status: Literal["proposed", "active", "retired"] | None = None
    title: str | None = Field(default=None, min_length=5, max_length=300)
    guidance: str | None = Field(default=None, min_length=10, max_length=4000)
    playbooks: list[str] | None = None


@app.post("/lessons", status_code=201)
def add_lesson(body: LessonIn, who: Principal = Depends(architect)) -> dict:
    lesson = governance.create_manual(body.org_profile, body.title, body.guidance, body.playbooks, who.subject,
                                      tenant=who.tenant)
    audit.record(who.subject, "lesson.create", lesson["ref"], {"title": body.title})
    return lesson


@app.patch("/lessons/{lesson_id}")
def edit_lesson(lesson_id: int, body: LessonPatch, who: Principal = Depends(architect)) -> dict:
    if governance.lesson_tenant(lesson_id) not in (who.tenant,):
        raise HTTPException(404, "Lesson not found")
    try:
        lesson = governance.update_lesson(lesson_id, who.subject, body.status, body.title, body.guidance,
                                          body.playbooks)
    except KeyError as exc:
        raise HTTPException(404, "Lesson not found") from exc
    audit.record(who.subject, f"lesson.{body.status or 'edit'}", lesson["ref"], {"title": lesson["title"]})
    return lesson


# ---------------------------------------------------------------- framework evolution (evolution.md)


class ProposalDecision(BaseModel):
    status: Literal["open", "accepted", "rejected", "done"]
    note: str | None = Field(default=None, max_length=2000)


@app.get("/evolution")
def framework_health(who: Principal = Depends(viewer)) -> dict:
    from . import evolution

    return evolution.health(who.tenant)


@app.post("/evolution/scan")
def framework_scan(who: Principal = Depends(architect)) -> dict:
    from . import evolution

    result = evolution.scan(who.tenant)
    audit.record(who.subject, "evolution.scan", who.tenant, result)
    return result


@app.post("/evolution/proposals/{proposal_id}")
def decide_proposal(proposal_id: int, body: ProposalDecision, who: Principal = Depends(architect)) -> dict:
    from . import evolution

    try:
        proposal = evolution.decide(proposal_id, who.tenant, body.status, who.subject, body.note)
    except KeyError as exc:
        raise HTTPException(404, "Proposal not found") from exc
    audit.record(who.subject, f"evolution.{body.status}", f"proposal:{proposal_id}", {"title": proposal["title"]})
    return proposal


@app.get("/evolution/changes.md", response_class=PlainTextResponse)
def framework_changes(who: Principal = Depends(viewer)) -> str:
    from . import evolution

    return evolution.changes_markdown(who.tenant)


# ---------------------------------------------------------------- tenants (tenancy.py)


class TenantIn(BaseModel):
    slug: str = Field(min_length=3, max_length=40)
    name: str = Field(min_length=2, max_length=200)
    org_profile: str = "default"
    monthly_budget_usd: float | None = Field(default=None, ge=0)
    email_domains: list[str] = Field(default_factory=list, max_length=20)


def _platform(request: Request) -> Principal:
    who = principal(request)
    if not who.platform:
        raise HTTPException(403, "This needs a platform admin")
    return who


@app.get("/tenants")
def tenants(who: Principal = Depends(viewer)) -> list[dict]:
    if who.platform:
        return tenancy.listing()
    return [t for t in [tenancy.get(who.tenant)] if t]


@app.post("/tenants", status_code=201)
def create_tenant(body: TenantIn, who: Principal = Depends(_platform)) -> dict:
    try:
        packs.get_org_profile(body.org_profile)
        created = tenancy.create(body.slug, body.name, who.subject, body.org_profile, body.monthly_budget_usd,
                                 body.email_domains)
    except (tenancy.TenancyError, packs.PackError) as exc:
        raise HTTPException(400, str(exc)) from exc
    audit.record(who.subject, "tenant.create", f"tenant:{body.slug}", {"name": body.name}, tenant=body.slug)
    return created


# ---------------------------------------------------------------- audit & metrics


@app.get("/audit")
def audit_log(limit: int = Query(500, le=5000), who: Principal = Depends(admin)) -> list[dict]:
    return audit.entries(limit, None if (who.platform or not tenancy.multi()) else who.tenant)


@app.get("/audit/verify")
def audit_verify(_: Principal = Depends(admin)) -> dict:
    return audit.verify()


@app.get("/metrics", response_class=PlainTextResponse)
def metrics(request: Request) -> str:
    if os.environ.get("SPECLOOM_METRICS_PUBLIC") != "1":
        principal(request)  # any signed-in identity
    lines: list[str] = []

    def metric(name: str, kind: str, help_text: str, samples: list[tuple[dict, float]]) -> None:
        lines.append(f"# HELP specloom_{name} {help_text}")
        lines.append(f"# TYPE specloom_{name} {kind}")
        for labels, value in samples:
            label = ",".join(f'{k}="{v}"' for k, v in labels.items())
            lines.append(f"specloom_{name}{{{label}}} {value}" if label else f"specloom_{name} {value}")

    with session_scope() as s:
        runs = s.execute(select(Run.status, func.count()).group_by(Run.status)).all()
        nodes = s.execute(select(Node.handler, Node.status, func.count()).group_by(Node.handler, Node.status)).all()
        cost = s.scalar(select(func.coalesce(func.sum(Run.spent_usd), 0.0))) or 0.0
        all_params = [n.params or {} for n in s.scalars(select(Node))]
        waits = [((a.decided_at or a.created_at) - a.created_at).total_seconds()
                 for a in s.scalars(select(Approval).where(Approval.decided_at.is_not(None)))]
    metric("runs", "gauge", "Runs by status", [({"status": st}, c) for st, c in runs])
    metric("tasks", "gauge", "Tasks by handler and status", [({"handler": h, "status": st}, c) for h, st, c in nodes])
    metric("task_loops_total", "counter", "Agent task loops used",
           [({}, sum(int(p.get("task_loops_used", 0)) for p in all_params))])
    metric("fix_loops_total", "counter", "Gate fix loops and review loops used",
           [({}, sum(int(p.get("loops_used", 0)) for p in all_params))])
    metric("cost_usd_total", "counter", "Total spend across runs", [({}, round(float(cost), 4))])
    metric("approval_wait_seconds_avg", "gauge", "Average time approvals waited",
           [({}, round(sum(waits) / len(waits), 1) if waits else 0.0)])
    return "\n".join(lines) + "\n"
