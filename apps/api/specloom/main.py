"""SpecLoom HTTP API."""

from __future__ import annotations

import asyncio
import logging
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from datetime import UTC, datetime
from pathlib import Path
from typing import Literal

from fastapi import FastAPI, HTTPException, Query, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import PlainTextResponse
from pydantic import BaseModel, Field, ValidationError
from sqlalchemy import select
from sse_starlette.sse import EventSourceResponse

from . import __version__, packs, service, workspace
from .config import get_settings
from .db import init_engine, session_scope
from .harness import list_harnesses
from .intake import Intake, review
from .models import Approval, Event, Project, Run
from .runner import emit_event, manager

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s %(message)s")


@asynccontextmanager
async def lifespan(_: FastAPI) -> AsyncIterator[None]:
    init_engine()
    recovered = manager.recover_interrupted()
    if recovered:
        logging.getLogger("specloom").warning("%s run(s) marked interrupted after restart", recovered)
    yield
    await manager.shutdown()


app = FastAPI(title="SpecLoom API", version=__version__, lifespan=lifespan)
app.add_middleware(
    CORSMiddleware,
    allow_origins=get_settings().cors_origins,
    allow_methods=["GET", "POST"],
    allow_headers=["Content-Type"],
)


# ---------------------------------------------------------------- meta & packs


@app.get("/health")
def health() -> dict[str, str]:
    return {"status": "ok", "version": __version__}


@app.get("/meta")
def meta() -> dict:
    settings = get_settings()
    return {
        "version": __version__,
        "workspace_root": str(settings.workspace_root),
        "sources_root": str(settings.sources_root) if settings.sources_root else None,
        "max_parallel": settings.max_parallel,
        "harnesses": list_harnesses(),
        "clouds": [packs.cloud_readiness(c) for c in packs.list_clouds()],
    }


@app.get("/packs")
def list_packs() -> dict:
    return {
        "stacks": packs.list_stacks(),
        "guardrails": packs.list_guardrails(),
        "org_profiles": packs.list_org_profiles(),
        "clouds": packs.list_clouds(),
    }


@app.get("/packs/guardrails/{pack_id}")
def guardrail_detail(pack_id: str) -> dict:
    try:
        return packs.get_guardrails(pack_id)
    except packs.PackError as exc:
        raise HTTPException(404, str(exc)) from exc


@app.get("/workspace")
def workspace_listing() -> dict:
    return {"products": workspace.list_products(), "sources": workspace.list_sources()}


# ---------------------------------------------------------------- intake & projects


def _validation_message(exc: ValidationError) -> str:
    return "; ".join(str(e.get("msg", "")).removeprefix("Value error, ") for e in exc.errors())


@app.post("/intake/review")
async def intake_review(request: Request) -> dict:
    try:
        intake = Intake.model_validate(await request.json())
    except ValidationError as exc:
        raise HTTPException(422, _validation_message(exc)) from exc
    return review(intake)


@app.post("/projects", status_code=201)
async def create_project(request: Request) -> dict:
    try:
        intake = Intake.model_validate(await request.json())
    except ValidationError as exc:
        raise HTTPException(422, _validation_message(exc)) from exc
    try:
        result = await asyncio.to_thread(service.create_project, intake)
    except service.ServiceError as exc:
        raise HTTPException(400, str(exc)) from exc
    return result


@app.get("/projects")
def projects() -> list[dict]:
    with session_scope() as s:
        out = []
        for p in s.scalars(select(Project).order_by(Project.id.desc())):
            runs = list(s.scalars(select(Run).where(Run.project_id == p.id).order_by(Run.id.desc())))
            out.append({**service.project_dict(p), "runs": [service.run_dict(r) for r in runs]})
        return out


# ---------------------------------------------------------------- runs


@app.get("/runs/{run_id}")
def run_detail(run_id: int) -> dict:
    detail = service.get_run_detail(run_id)
    if detail is None:
        raise HTTPException(404, "Run not found")
    detail["run"]["active"] = manager.is_active(run_id)
    return detail


class RunAction(BaseModel):
    action: Literal["start", "pause", "resume", "cancel"]


@app.post("/runs/{run_id}/actions")
async def run_action(run_id: int, body: RunAction) -> dict:
    detail = service.get_run_detail(run_id)
    if detail is None:
        raise HTTPException(404, "Run not found")
    status = detail["run"]["status"]
    if body.action == "start":
        if status not in ("draft",):
            raise HTTPException(409, f"Run is {status}; use resume")
        manager.start(run_id)
    elif body.action == "resume":
        if status not in ("paused", "failed", "interrupted", "cancelled"):
            raise HTTPException(409, f"Run is {status}; nothing to resume")
        manager.resume(run_id)
    elif body.action == "pause":
        if not manager.is_active(run_id):
            raise HTTPException(409, "Run is not active")
        manager.pause(run_id)
    elif body.action == "cancel":
        if manager.is_active(run_id):
            manager.cancel(run_id)
        else:
            with session_scope() as s:
                run = s.get(Run, run_id)
                assert run is not None
                run.status = "cancelled"
            emit_event(run_id, "Run cancelled")
    return {"ok": True}


@app.get("/runs/{run_id}/dot", response_class=PlainTextResponse)
def run_dot(run_id: int) -> str:
    with session_scope() as s:
        run = s.get(Run, run_id)
        if run is None:
            raise HTTPException(404, "Run not found")
        return run.dot


@app.get("/runs/{run_id}/events/list")
def events_list(run_id: int, after: int = 0, limit: int = Query(500, le=2000)) -> list[dict]:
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
async def events_stream(run_id: int, request: Request, after: int = 0) -> EventSourceResponse:
    async def gen():
        last = after
        idle = 0
        while not await request.is_disconnected():
            batch = await asyncio.to_thread(_events, run_id, last, 200)
            for ev in batch:
                last = ev["seq"]
                yield {"event": "log", "id": str(ev["seq"]), "data": _json(ev)}
            if batch:
                idle = 0
            else:
                idle += 1
                if idle % 20 == 0:
                    yield {"event": "ping", "data": "{}"}
            await asyncio.sleep(0.7)

    return EventSourceResponse(gen())


def _json(obj: dict) -> str:
    import json

    return json.dumps(obj, ensure_ascii=False)


@app.get("/runs/{run_id}/files")
def run_files(run_id: int) -> dict:
    path = _product_path(run_id)
    return {"workspace_path": str(path), "files": workspace.list_spec_files(path)}


@app.get("/runs/{run_id}/deployment")
def run_deployment(run_id: int) -> dict:
    from .runner.gates import output_urls, read_outputs

    outputs = read_outputs(_product_path(run_id))
    if outputs is None:
        return {"deployed": False}
    return {"deployed": True, "urls": output_urls(outputs), "resources": outputs.get("resources", []),
            "mobile_builds": outputs.get("mobile_builds", []), "simulated": bool(outputs.get("simulated"))}


@app.get("/runs/{run_id}/file", response_class=PlainTextResponse)
def run_file(run_id: int, path: str) -> str:
    try:
        return workspace.read_product_file(_product_path(run_id), path)
    except workspace.WorkspaceError as exc:
        raise HTTPException(404, str(exc)) from exc


def _product_path(run_id: int) -> Path:
    with session_scope() as s:
        run = s.get(Run, run_id)
        if run is None:
            raise HTTPException(404, "Run not found")
        project = s.get(Project, run.project_id)
        assert project is not None
        return Path(project.workspace_path)


# ---------------------------------------------------------------- approvals


class Decision(BaseModel):
    decision: Literal["approved", "rejected"]
    comment: str | None = Field(default=None, max_length=2000)


@app.post("/approvals/{approval_id}")
async def decide(approval_id: int, body: Decision) -> dict:
    with session_scope() as s:
        appr = s.get(Approval, approval_id)
        if appr is None:
            raise HTTPException(404, "Approval not found")
        if appr.status != "pending":
            raise HTTPException(409, f"Already {appr.status}")
        appr.status = body.decision
        appr.comment = body.comment
        appr.decided_at = datetime.now(UTC)
        run_id, title = appr.run_id, appr.title
    emit_event(run_id, f"{body.decision.capitalize()}: {title}{' — ' + body.comment if body.comment else ''}",
               "info" if body.decision == "approved" else "warn")
    if manager.is_active(run_id):
        manager.notify(run_id)
    else:
        with session_scope() as s:
            run = s.get(Run, run_id)
            resumable = run is not None and run.status in ("waiting", "interrupted")
        if resumable:
            manager.start(run_id)
    return {"ok": True}
