"""Application service: turn a validated intake into a project, a product workspace and a compiled run."""

from __future__ import annotations

from datetime import UTC, datetime
from typing import Any

from sqlalchemy import select

from . import packs, workspace
from .config import get_settings
from .db import session_scope
from .graph import compile_graph, to_dot
from .harness import get_harness
from .intake import Intake, slugify
from .models import Approval, Node, Project, Run
from .runner import emit_event


class ServiceError(ValueError):
    pass


def create_project(intake: Intake) -> dict[str, Any]:
    try:
        stack = packs.get_stack(intake.stack)
        guardrails = packs.get_guardrails(intake.guardrails)
        org = packs.get_org_profile(intake.org_profile)
        harness = get_harness(intake.harness)
        cloud = packs.get_cloud(intake.deploy_target)
    except (packs.PackError, KeyError) as exc:
        raise ServiceError(str(exc)) from exc
    if intake.harness != "simulated":
        readiness = packs.cloud_readiness(cloud)
        if not readiness["ready"]:
            raise ServiceError(f"{cloud['name']} is not ready for deployment. {readiness['note']}. "
                               "Fix this first, or deploy to 'This computer' to try the product locally.")
    allowed = org.get("models", {}).get("allowed_harnesses")
    if allowed and intake.harness not in allowed:
        raise ServiceError(f"Harness '{intake.harness}' is not allowed by Org Profile '{org['id']}'")
    ok, note = harness.available()
    if not ok:
        raise ServiceError(f"Harness '{intake.harness}' is not ready: {note}")
    org_budget = org.get("budgets", {}).get("per_change_usd" if intake.door == "change" else "per_project_usd")
    pack_budget = guardrails.get("cost", {}).get("project_budget_usd")
    caps = [b for b in (org_budget, pack_budget) if b]
    budget = min([intake.budget_usd, *caps]) if caps else intake.budget_usd

    slug = slugify(intake.name)
    extra: dict[str, Any] = {}
    branch: str | None = None
    try:
        if intake.door == "new":
            product_dir = workspace.unique_dir(slug)
            workspace.init_product(product_dir, intake.name, intake.description)
        elif intake.door == "change":
            assert intake.target_product
            product_dir = workspace.resolve_target(intake.target_product)
            branch = f"change/{datetime.now(UTC):%Y%m%d%H%M%S}-{slug}"[:120]
            workspace.create_branch(product_dir, branch)
        else:
            source_dir = workspace.resolve_source(intake.source_path, intake.source_git_url, slug)
            product_dir = workspace.unique_dir(f"{slug}-adopted")
            workspace.init_product(
                product_dir, intake.name,
                intake.description or f"Corporate-grade migration of {intake.source_path or intake.source_git_url}.",
            )
            extra["_source_dir"] = str(source_dir)
    except workspace.WorkspaceError as exc:
        raise ServiceError(str(exc)) from exc

    change_id = branch.split("/")[-1][:14] if branch else "c1"
    nodes = compile_graph(intake, stack, org, change_id=change_id, guardrails=guardrails, cloud=cloud)
    dot = to_dot(nodes, intake.name, budget)
    intake_data = {**intake.model_dump(), **extra}

    with session_scope() as s:
        project = Project(
            name=intake.name, slug=slug, door=intake.door, workspace_path=str(product_dir),
            source=intake.source_git_url or intake.source_path or intake.target_product,
            stack=intake.stack, guardrails=intake.guardrails, org_profile=intake.org_profile, intake=intake_data,
        )
        s.add(project)
        s.flush()
        run = Run(
            project_id=project.id, harness=intake.harness, autonomy=intake.autonomy, budget_usd=budget,
            max_parallel=intake.max_parallel or get_settings().max_parallel, branch=branch, dot=dot,
        )
        s.add(run)
        s.flush()
        for spec in nodes:
            s.add(Node(
                run_id=run.id, key=spec.key, title=spec.title, wave=spec.wave, lane=spec.lane, role=spec.role,
                handler=spec.handler, tier=spec.tier, check=spec.check, approver=spec.approver,
                required=spec.required, depends_on=spec.depends_on, owns=spec.owns,
                instructions=spec.instructions, params=spec.params,
                max_attempts=1 if spec.handler != "agent" else 2,
            ))
        project_id, run_id = project.id, run.id
    emit_event(run_id, f"Project created at {product_dir} with {len(nodes)} tasks. Budget ${budget:.2f}.")
    if branch:
        emit_event(run_id, f"Working on branch {branch}")
    return {"project_id": project_id, "run_id": run_id, "workspace_path": str(product_dir), "tasks": len(nodes)}


def project_dict(p: Project) -> dict[str, Any]:
    return {
        "id": p.id, "name": p.name, "slug": p.slug, "door": p.door, "workspace_path": p.workspace_path,
        "source": p.source, "stack": p.stack, "guardrails": p.guardrails, "org_profile": p.org_profile,
        "intake": {k: v for k, v in (p.intake or {}).items() if not k.startswith("_")},
        "created_at": p.created_at.isoformat(),
    }


def run_dict(r: Run, include_dot: bool = False) -> dict[str, Any]:
    data = {
        "id": r.id, "project_id": r.project_id, "status": r.status, "harness": r.harness, "autonomy": r.autonomy,
        "budget_usd": r.budget_usd, "spent_usd": round(r.spent_usd, 4), "max_parallel": r.max_parallel,
        "branch": r.branch, "error": r.error, "created_at": r.created_at.isoformat(),
        "started_at": r.started_at.isoformat() if r.started_at else None,
        "finished_at": r.finished_at.isoformat() if r.finished_at else None,
    }
    if include_dot:
        data["dot"] = r.dot
    return data


def node_dict(n: Node) -> dict[str, Any]:
    return {
        "key": n.key, "title": n.title, "wave": n.wave, "lane": n.lane, "role": n.role, "handler": n.handler,
        "tier": n.tier, "check": n.check, "approver": n.approver, "required": n.required,
        "depends_on": n.depends_on, "owns": n.owns, "status": n.status, "attempts": n.attempts,
        "cost_usd": round(n.cost_usd, 4), "summary": n.summary,
        "task_no": (n.params or {}).get("task_no"),
        "task_loops": (n.params or {}).get("task_loops_used", 0),
        "gate_loops": (n.params or {}).get("loops_used", 0),
        "started_at": n.started_at.isoformat() if n.started_at else None,
        "finished_at": n.finished_at.isoformat() if n.finished_at else None,
    }


def get_run_detail(run_id: int) -> dict[str, Any] | None:
    with session_scope() as s:
        run = s.get(Run, run_id)
        if run is None:
            return None
        project = s.get(Project, run.project_id)
        nodes = list(s.scalars(select(Node).where(Node.run_id == run_id).order_by(Node.wave, Node.key)))
        approvals = list(s.scalars(select(Approval).where(Approval.run_id == run_id).order_by(Approval.id)))
        return {
            "run": run_dict(run),
            "project": project_dict(project) if project else None,
            "nodes": [node_dict(n) for n in nodes],
            "approvals": [
                {"id": a.id, "node_key": a.node_key, "title": a.title, "approver_role": a.approver_role,
                 "status": a.status, "comment": a.comment, "created_at": a.created_at.isoformat()}
                for a in approvals
            ],
        }
