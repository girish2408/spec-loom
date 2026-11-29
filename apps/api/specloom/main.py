"""SpecLoom HTTP API — the control plane (enterprise.md §1).

The API never runs tasks or product code and never holds model or cloud credentials. It validates requests,
enforces roles, writes commands for the worker and serves state.
"""

from __future__ import annotations

import asyncio
import json
import logging
import os
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from datetime import UTC, datetime
from pathlib import Path
from typing import Literal

from fastapi import Depends, FastAPI, HTTPException, Query, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import PlainTextResponse
from pydantic import BaseModel, Field, ValidationError
from sqlalchemy import func, select
from sse_starlette.sse import EventSourceResponse

from . import __version__, audit, governance, packs, service, workspace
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
    allow_methods=["GET", "POST"],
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


app.add_middleware(StripApiPrefix)
app.add_middleware(PortalMiddleware)  # outermost: bundled portal at /, API at /api (pip install)

viewer = require("viewer")
requester = require("requester")
admin = require("admin")
architect = require("architect")


# ---------------------------------------------------------------- identity


@app.get("/health")
def health() -> dict[str, str]:
    return {"status": "ok", "version": __version__}


@app.get("/auth/me")
def me(request: Request) -> dict:
    who = principal(request)
    return {"subject": who.subject, "roles": sorted(who.roles), "mode": who.mode}


class TokenRequest(BaseModel):
    name: str = Field(min_length=2, max_length=120)
    subject: str = Field(min_length=2, max_length=200)
    roles: list[str] = Field(min_length=1)


@app.post("/auth/tokens", status_code=201)
def create_token(body: TokenRequest, who: Principal = Depends(admin)) -> dict:
    token = new_token()
    with session_scope() as s:
        row = ApiToken(name=body.name, subject=body.subject, roles=sorted(set(body.roles)),
                       token_hash=hash_token(token), created_by=who.subject)
        s.add(row)
        s.flush()
        token_id = row.id
    audit.record(who.subject, "token.create", f"token:{token_id}", {"subject": body.subject, "roles": body.roles})
    return {"id": token_id, "token": token, "note": "Shown once. Store it in a password manager."}


@app.get("/auth/tokens")
def list_tokens(_: Principal = Depends(admin)) -> list[dict]:
    with session_scope() as s:
        return [{"id": t.id, "name": t.name, "subject": t.subject, "roles": t.roles, "created_by": t.created_by,
                 "created_at": t.created_at.isoformat(),
                 "last_used_at": t.last_used_at.isoformat() if t.last_used_at else None,
                 "revoked": t.revoked_at is not None} for t in s.scalars(select(ApiToken).order_by(ApiToken.id))]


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
    return {
        "version": __version__,
        "workspace_root": str(settings.workspace_root),
        "sources_root": str(settings.sources_root) if settings.sources_root else None,
        "max_parallel": settings.max_parallel,
        "auth_mode": auth_mode(),
        "embedded_worker": embedded_worker(),
        "worker_online": caps.get("worker_online", False),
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
def workspace_listing(_: Principal = Depends(viewer)) -> dict:
    return {"products": workspace.list_products(), "sources": workspace.list_sources()}


# ---------------------------------------------------------------- intake & projects


def _validation_message(exc: ValidationError) -> str:
    return "; ".join(str(e.get("msg", "")).removeprefix("Value error, ") for e in exc.errors())


@app.post("/intake/review")
async def intake_review(request: Request, _: Principal = Depends(requester)) -> dict:
    try:
        intake = Intake.model_validate(await request.json())
    except ValidationError as exc:
        raise HTTPException(422, _validation_message(exc)) from exc
    result = review(intake)
    lessons = governance.lessons_for(intake.org_profile, intake.stack, intake.deploy_target)
    result["lessons"] = [{"ref": x["ref"], "title": x["title"], "playbooks": x["playbooks"]} for x in lessons]
    return result


@app.post("/projects", status_code=201)
async def create_project(request: Request, who: Principal = Depends(requester)) -> dict:
    try:
        intake = Intake.model_validate(await request.json())
    except ValidationError as exc:
        raise HTTPException(422, _validation_message(exc)) from exc
    try:
        return await asyncio.to_thread(service.create_project, intake, who.subject)
    except service.ServiceError as exc:
        raise HTTPException(400, str(exc)) from exc


@app.get("/projects")
def projects(_: Principal = Depends(viewer)) -> list[dict]:
    with session_scope() as s:
        out = []
        for p in s.scalars(select(Project).order_by(Project.id.desc())):
            runs = list(s.scalars(select(Run).where(Run.project_id == p.id).order_by(Run.id.desc())))
            out.append({**service.project_dict(p), "runs": [service.run_dict(r) for r in runs]})
        return out


# ---------------------------------------------------------------- runs


@app.get("/runs/{run_id}")
def run_detail(run_id: int, _: Principal = Depends(viewer)) -> dict:
    detail = service.get_run_detail(run_id)
    if detail is None:
        raise HTTPException(404, "Run not found")
    return detail


class RunAction(BaseModel):
    action: Literal["start", "pause", "resume", "cancel"]


@app.post("/runs/{run_id}/actions")
def run_action(run_id: int, body: RunAction, who: Principal = Depends(requester)) -> dict:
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


class OpsRequest(BaseModel):
    op: Literal["rollback", "destroy"]
    environment: str = Field(min_length=1, max_length=40, pattern=r"^[a-z0-9-]+$")
    tag: str | None = Field(default=None, max_length=60, pattern=r"^v[0-9][\w.\-]*$")


@app.post("/runs/{run_id}/ops", status_code=201)
def run_ops(run_id: int, body: OpsRequest, request: Request) -> dict:
    who = principal(request)
    if not who.has("release-manager"):
        raise HTTPException(403, "Rollback and destroy need the 'release-manager' or 'admin' role")
    try:
        result = service.create_ops_run(run_id, body.op, body.environment, body.tag, who.subject)
    except service.ServiceError as exc:
        raise HTTPException(400, str(exc)) from exc
    enqueue(result["run_id"], "start", who.subject)
    return result


@app.get("/runs/{run_id}/dot", response_class=PlainTextResponse)
def run_dot(run_id: int, _: Principal = Depends(viewer)) -> str:
    with session_scope() as s:
        run = s.get(Run, run_id)
        if run is None:
            raise HTTPException(404, "Run not found")
        return run.dot


@app.get("/runs/{run_id}/events/list")
def events_list(run_id: int, after: int = 0, limit: int = Query(500, le=2000),
                _: Principal = Depends(viewer)) -> list[dict]:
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
                        _: Principal = Depends(viewer)) -> EventSourceResponse:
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
def run_files(run_id: int, _: Principal = Depends(viewer)) -> dict:
    path = _product_path(run_id)
    return {"workspace_path": str(path), "files": workspace.list_spec_files(path)}


@app.get("/runs/{run_id}/file", response_class=PlainTextResponse)
def run_file(run_id: int, path: str, _: Principal = Depends(viewer)) -> str:
    try:
        return workspace.read_product_file(_product_path(run_id), path)
    except workspace.WorkspaceError as exc:
        raise HTTPException(404, str(exc)) from exc


@app.get("/runs/{run_id}/deployment")
def run_deployment(run_id: int, _: Principal = Depends(viewer)) -> dict:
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
        assert project is not None
        return Path(project.workspace_path)


# ---------------------------------------------------------------- approvals (reviews over time)


class Decision(BaseModel):
    decision: Literal["approved", "changes_requested", "rejected"]
    comment: str | None = Field(default=None, max_length=8000)


@app.post("/approvals/{approval_id}")
def decide(approval_id: int, body: Decision, request: Request) -> dict:
    who = principal(request)
    if body.decision != "approved" and not (body.comment or "").strip():
        raise HTTPException(422, "A comment is required when requesting changes or rejecting")
    with session_scope() as s:
        appr = s.get(Approval, approval_id)
        if appr is None:
            raise HTTPException(404, "Approval not found")
        if not who.has(appr.approver_role):
            raise HTTPException(403, f"Only '{appr.approver_role}' (or admin) can decide this approval")
        if appr.status != "pending":
            raise HTTPException(409, f"Already {appr.status}")
        node = s.scalar(select(Node).where(Node.run_id == appr.run_id, Node.key == appr.node_key))
        if body.decision == "changes_requested" and not (node and (node.params or {}).get("fix_targets")):
            raise HTTPException(422, "This approval cannot send work back; approve or reject it")
        appr.status = body.decision
        appr.comment = body.comment
        appr.decided_by = who.subject
        appr.decided_at = datetime.now(UTC)
        run_id, title, node_key, rnd = appr.run_id, appr.title, appr.node_key, appr.round
        run = s.get(Run, run_id)
        project = s.get(Project, run.project_id) if run else None
        product_dir = project.workspace_path if project else None
        cr_ref = (project.intake or {}).get("cr_ref") if project else None
    from .runner import emit_event

    label = {"approved": "Approved", "changes_requested": "Changes requested", "rejected": "Rejected"}[body.decision]
    emit_event(run_id, f"{label} by {who.subject}: {title}{' — ' + body.comment if body.comment else ''}",
               "info" if body.decision == "approved" else "warn")
    audit.record(who.subject, f"approval.{body.decision}", f"run:{run_id}",
                 {"approval": approval_id, "title": title, "comment": body.comment})
    if product_dir:
        governance.append(product_dir, "decision", f"{label}: {title}", status=body.decision, actor=who.subject,
                          run_id=run_id, detail={"approval": approval_id, "node": node_key, "round": rnd,
                                                 "comment": body.comment})
        if node_key in ("a.cr", "a.replatform") and cr_ref and body.decision != "changes_requested":
            governance.cr_status(product_dir, cr_ref, "approved" if body.decision == "approved" else "rejected",
                                 actor=who.subject, run_id=run_id, note=body.comment or "")
    enqueue(run_id, "wake", who.subject)
    return {"ok": True}


# ---------------------------------------------------------------- keys (secrets_store.py)


class KeyIn(BaseModel):
    value: str = Field(min_length=1, max_length=20000)


@app.get("/settings/keys")
def list_keys(_: Principal = Depends(admin)) -> dict:
    from . import secrets_store

    caps = service.capabilities()
    return {"stored": secrets_store.listing(), "allowed": secrets_store.allowed_names(),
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
        secrets_store.put(name, body.value, who.subject, public)
    except secrets_store.SecretError as exc:
        raise HTTPException(400, str(exc)) from exc
    if embedded_worker():
        secrets_store.load_into_env()
    audit.record(who.subject, "key.set", name, {})
    return {"ok": True, "name": name}


@app.delete("/settings/keys/{name}")
def delete_key(name: str, who: Principal = Depends(admin)) -> dict:
    from . import secrets_store

    if not secrets_store.delete(name):
        raise HTTPException(404, "No such key")
    if embedded_worker():
        secrets_store.load_into_env()
    audit.record(who.subject, "key.delete", name, {})
    return {"ok": True}


# ---------------------------------------------------------------- governance (governance.md)


def _ledger_product(product: str) -> str:
    match = next((p for p in governance.products() if product in (p["folder"], p["product_path"])), None)
    if match is None:
        raise HTTPException(404, f"No ledger for product '{product}'")
    return match["product_path"]


@app.get("/governance/products")
def governance_products(_: Principal = Depends(viewer)) -> list[dict]:
    return [{k: v for k, v in p.items() if k != "product_path"} | {"product": p["folder"]}
            for p in governance.products()]


@app.get("/governance/ledger")
def governance_ledger(product: str, _: Principal = Depends(viewer)) -> dict:
    path = _ledger_product(product)
    return {"product": Path(path).name, "verify": governance.verify(path), "entries": governance.entries(path),
            "change_requests": governance.change_requests(path)}


class ChangeRequestIn(BaseModel):
    title: str = Field(min_length=3, max_length=200)
    description: str = Field(min_length=10, max_length=4000)
    change_type: Literal["bug", "feature"] = "feature"


@app.post("/runs/{run_id}/change-requests", status_code=201)
def raise_change_request(run_id: int, body: ChangeRequestIn, who: Principal = Depends(requester)) -> dict:
    try:
        return service.raise_change_request(run_id, body.title, body.description, body.change_type, who.subject)
    except service.ServiceError as exc:
        raise HTTPException(404, str(exc)) from exc


@app.get("/lessons")
def lessons(org: str | None = None, status: str | None = None, _: Principal = Depends(viewer)) -> list[dict]:
    return governance.list_lessons(org, status)


@app.get("/lessons/export", response_class=PlainTextResponse)
def lessons_export(org: str | None = None, _: Principal = Depends(viewer)) -> str:
    return governance.export_markdown(org)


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
    lesson = governance.create_manual(body.org_profile, body.title, body.guidance, body.playbooks, who.subject)
    audit.record(who.subject, "lesson.create", lesson["ref"], {"title": body.title})
    return lesson


@app.patch("/lessons/{lesson_id}")
def edit_lesson(lesson_id: int, body: LessonPatch, who: Principal = Depends(architect)) -> dict:
    try:
        lesson = governance.update_lesson(lesson_id, who.subject, body.status, body.title, body.guidance,
                                          body.playbooks)
    except KeyError as exc:
        raise HTTPException(404, "Lesson not found") from exc
    audit.record(who.subject, f"lesson.{body.status or 'edit'}", lesson["ref"], {"title": lesson["title"]})
    return lesson


# ---------------------------------------------------------------- audit & metrics


@app.get("/audit")
def audit_log(limit: int = Query(500, le=5000), _: Principal = Depends(admin)) -> list[dict]:
    return audit.entries(limit)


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
