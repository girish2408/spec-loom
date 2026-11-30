"""Application service: turn a validated intake into a project, a product workspace and a compiled run."""

from __future__ import annotations

from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from sqlalchemy import select

from . import audit, governance, packs, repos, workspace
from .config import get_settings
from .db import session_scope
from .graph import compile_graph, to_dot
from .harness import get_harness
from .intake import Intake, slugify
from .models import Approval, Node, Project, Run
from .runner import emit_event


class ServiceError(ValueError):
    pass


def capabilities() -> dict:
    import os

    from .worker import capabilities as worker_caps

    return worker_caps(os.environ.get("SPECLOOM_EMBEDDED_WORKER", "1") == "1")


HARNESS_KEYS = {"claude_code": ["ANTHROPIC_API_KEY", "CLAUDE_CODE_OAUTH_TOKEN", "CLAUDE_CODE_USE_BEDROCK",
                                 "CLAUDE_CODE_USE_VERTEX"],
                "codex": ["OPENAI_API_KEY"], "generic": ["GENERIC_API_KEY", "GENERIC_BASE_URL"]}


def create_project(intake: Intake, actor: str = "local-admin", tenant: str = "default") -> dict[str, Any]:
    from . import tenancy

    with tenancy.use(tenant):
        return _create_project(intake, actor, tenant)


def _tenant_ready(tenant: str, harness: str) -> None:
    """A tenant's runs use its own keys (Settings → Keys); the platform's keys only with SPECLOOM_TENANT_KEY_FALLBACK=1."""
    import os

    from . import secrets_store

    if tenant == "default" or harness == "simulated":
        return
    stored = set(secrets_store.names(tenant))
    if stored & set(HARNESS_KEYS.get(harness, [])):
        return
    if os.environ.get("SPECLOOM_TENANT_KEY_FALLBACK") == "1":
        return
    raise ServiceError(f"Your organisation has no key for '{harness}' yet. An admin adds it in Settings → Keys.")


def _attach_code_index(product_dir: Path, slug: str, intake: Intake, nodes: list[Any]) -> None:
    """Large codebases: each agent task gets the files most relevant to it, not the whole repository."""
    import json

    try:
        idx = repos.index(product_dir)
    except OSError:
        return
    if idx["n"] < 30:  # small repos: the agent can look around itself
        return
    folder = workspace.workspace_root() / ".index"
    folder.mkdir(parents=True, exist_ok=True)
    (folder / f"{slug}.json").write_text(json.dumps({k: v for k, v in idx.items() if k != "df"}), encoding="utf-8")
    for node in nodes:
        if node.handler != "agent":
            continue
        block = repos.context_block(idx, " ".join([node.title, intake.name, intake.description,
                                                   *node.params.get("features", [])]))
        if block:
            node.instructions = f"{node.instructions}\n\n{block}"


def _create_project(intake: Intake, actor: str, tenant: str) -> dict[str, Any]:
    from . import tenancy

    if tenant != "default" and intake.org_profile == "default":
        info = tenancy.get(tenant)
        if info and info.get("org_profile"):
            intake = intake.model_copy(update={"org_profile": info["org_profile"]})
    try:
        stack = packs.get_stack(intake.stack)
        guardrails = packs.get_guardrails(intake.guardrails)
        org = packs.get_org_profile(intake.org_profile)
        get_harness(intake.harness)
        cloud = packs.get_cloud(intake.deploy_target)
    except (packs.PackError, KeyError) as exc:
        raise ServiceError(str(exc)) from exc
    caps = capabilities()
    if not caps.get("worker_online"):
        raise ServiceError("No SpecLoom worker is online to run this project. Ask your admin to start the worker.")
    harness_state = next((h for h in caps.get("harnesses", []) if h["id"] == intake.harness), None)
    if harness_state is None or not harness_state["available"]:
        note = harness_state["note"] if harness_state else "unknown harness"
        raise ServiceError(f"Harness '{intake.harness}' is not ready: {note}")
    if intake.harness != "simulated":
        readiness = next((c for c in caps.get("clouds", []) if c["id"] == cloud["id"]), None)
        if readiness is None or not readiness["ready"]:
            note = readiness["note"] if readiness else "unknown target"
            raise ServiceError(f"{cloud['name']} is not ready for deployment. {note}. "
                               "Fix this first, or deploy to 'This computer' to try the product locally.")
    allowed = org.get("models", {}).get("allowed_harnesses")
    if allowed and intake.harness not in allowed:
        raise ServiceError(f"Harness '{intake.harness}' is not allowed by Org Profile '{org['id']}'")
    from . import providers

    if refusal := providers.check(intake.harness, org):
        raise ServiceError(refusal)
    org_budget = org.get("budgets", {}).get("per_change_usd" if intake.door == "change" else "per_project_usd")
    pack_budget = guardrails.get("cost", {}).get("project_budget_usd")
    limits = [b for b in (org_budget, pack_budget) if b]
    budget = min([intake.budget_usd, *limits]) if limits else intake.budget_usd
    try:
        tenancy.check_budget(tenant, budget)
    except tenancy.TenancyError as exc:
        raise ServiceError(str(exc)) from exc
    _tenant_ready(tenant, intake.harness)

    slug = slugify(intake.name)
    extra: dict[str, Any] = {}
    branch: str | None = None
    try:
        if intake.door == "new":
            product_dir = workspace.unique_dir(slug)
            workspace.init_product(product_dir, intake.name, intake.description)
        elif intake.door == "change":
            if not intake.target_product:  # explicit: asserts vanish under python -O
                raise RuntimeError("internal invariant failed: intake.target_product")
            product_dir = workspace.resolve_target(intake.target_product)
            external = intake.target_product.startswith(("https://", "git@"))
            if external:  # someone else's repository: follow its conventions, deliver a pull request
                stack = repos.stack_from_repo(product_dir, stack)
                lanes = [x for x in stack.get("lanes", {}) if x != "docs"]
                intake = intake.model_copy(update={
                    "deliver_as": intake.deliver_as or "pull_request",
                    "affected_lanes": intake.affected_lanes or lanes})
            intake = _cloud_rules_for_change(product_dir, intake)
            cr_ref = _claim_cr(product_dir, intake)
            intake = intake.model_copy(update={"cr_ref": cr_ref})
            prefix = (stack.get("repo_conventions") or {}).get("branch_prefix", "change/")
            branch = f"{prefix}{cr_ref.lower()}-{datetime.now(UTC):%m%d%H%M%S}-{slug}"[:120]
            workspace.create_branch(product_dir, branch)
        elif intake.adopt_mode == "in_place":
            if not intake.source_git_url:
                raise ServiceError("Adopting in place needs the repository's Git URL (source_git_url)")
            product_dir = workspace.resolve_target(intake.source_git_url)
            stack = repos.stack_from_repo(product_dir, stack)
            prefix = (stack.get("repo_conventions") or {}).get("branch_prefix", "feature/")
            branch = f"{prefix}specloom-adopt-{datetime.now(UTC):%m%d%H%M%S}"[:120]
            workspace.create_branch(product_dir, branch)
            extra["_source_dir"] = str(product_dir)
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

    change_id = intake.cr_ref.lower() if intake.cr_ref else "c1"
    lessons = governance.lessons_for(org["id"], intake.stack, intake.deploy_target, tenant)
    nodes = compile_graph(intake, stack, org, change_id=change_id, guardrails=guardrails, cloud=cloud, lessons=lessons)
    if intake.door in ("change", "adopt"):
        _attach_code_index(product_dir, slug, intake, nodes)
    applied = {ref for spec in nodes for ref in spec.params.get("lessons", [])}
    dot = to_dot(nodes, intake.name, budget)
    intake_data = {**intake.model_dump(), **extra}

    with session_scope() as s:
        project = Project(
            tenant=tenant, name=intake.name, slug=slug, door=intake.door, workspace_path=str(product_dir),
            source=intake.source_git_url or intake.source_path or intake.target_product,
            stack=intake.stack, guardrails=intake.guardrails, org_profile=intake.org_profile, intake=intake_data,
        )
        s.add(project)
        s.flush()
        run = Run(
            project_id=project.id, harness=intake.harness, autonomy=intake.autonomy, budget_usd=budget,
            max_parallel=intake.max_parallel or get_settings().max_parallel, branch=branch, dot=dot,
            work_ref=branch or "main", kind="delivery", created_by=actor,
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
    if intake.cloud_decision == "deferred" and intake.door != "change":
        from .portability import CLOUD_NAMES, candidates

        clouds = candidates(list(intake.cloud_candidates), guardrails)
        governance.append(product_dir, "decision",
                          f"Cloud decision deferred (candidates: {', '.join(CLOUD_NAMES[c] for c in clouds)})",
                          status="open", actor=actor, run_id=run_id,
                          detail={"cloud_decision": "deferred", "candidates": clouds})
    if intake.cr_ref:
        governance.cr_status(product_dir, intake.cr_ref, "in_progress", actor=actor, run_id=run_id,
                             note=f"branch {branch}")
    if applied:
        governance.mark_applied(applied)
        governance.append(product_dir, "lessons_applied", f"{len(applied)} lesson(s) from earlier projects applied",
                          run_id=run_id, actor=actor, detail={"lessons": sorted(applied)})
        emit_event(run_id, f"Applied {len(applied)} lesson(s) from earlier projects: {', '.join(sorted(applied))}")
    audit.record(actor, "project.create", f"run:{run_id}",
                 {"project": intake.name, "door": intake.door, "target": intake.deploy_target,
                  "harness": intake.harness, "autonomy": intake.autonomy, "guidelines": bool(intake.guidelines_text)})
    if branch:
        emit_event(run_id, f"Working on branch {branch}")
    return {"project_id": project_id, "run_id": run_id, "workspace_path": str(product_dir), "tasks": len(nodes)}


def _cloud_rules_for_change(product_dir: Path, intake: Intake) -> Intake:
    """A product whose cloud is still undecided stays portable and local until a 'Move to cloud' CR (portability.md)."""
    status = governance.cloud_status(product_dir)
    if not status["deferred"] or intake.change_type == "replatform":
        return intake
    if intake.deploy_target != "local":
        raise ServiceError("This product's cloud is not chosen yet. Start a 'Move to cloud' change request first, or "
                           "deploy this change to 'This computer'.")
    return intake.model_copy(update={"cloud_decision": "deferred", "cloud_candidates": status["candidates"]})


def _claim_cr(product_dir: Path, intake: Intake) -> str:
    """Every change run is a change request (governance.md §2): link a raised CR, or open a new one."""
    if intake.cr_ref:
        cr = next((c for c in governance.change_requests(product_dir) if c["ref"] == intake.cr_ref), None)
        if cr is None:
            raise ServiceError(f"{intake.cr_ref} is not in the ledger of this product")
        if cr["status"] not in ("proposed", "failed", "cancelled"):
            raise ServiceError(f"{intake.cr_ref} is already {cr['status']}")
        return intake.cr_ref
    return governance.append(product_dir, "change_request", intake.name, status="proposed",
                             detail={"change_type": intake.change_type, "description": intake.description[:2000]})


def raise_change_request(run_id: int, title: str, description: str, change_type: str, actor: str) -> dict[str, Any]:
    """Record a change request without starting work (governance.md §2.2)."""
    with session_scope() as s:
        run = s.get(Run, run_id)
        project = s.get(Project, run.project_id) if run else None
        if project is None:
            raise ServiceError("Run not found")
        product_dir = Path(project.workspace_path)
    ref = governance.append(product_dir, "change_request", title, status="proposed", actor=actor, run_id=run_id,
                            detail={"change_type": change_type, "description": description[:4000],
                                    "raised_from_run": run_id})
    audit.record(actor, "change_request.raise", f"run:{run_id}", {"cr": ref, "title": title})
    return {"ref": ref, "product": product_dir.name}


def project_dict(p: Project) -> dict[str, Any]:
    return {
        "id": p.id, "name": p.name, "slug": p.slug, "door": p.door, "workspace_path": p.workspace_path,
        "source": p.source, "stack": p.stack, "guardrails": p.guardrails, "org_profile": p.org_profile,
        "intake": {k: v for k, v in (p.intake or {}).items() if not k.startswith("_")},
        "created_at": p.created_at.isoformat(),
    }


def run_dict(r: Run, include_dot: bool = False) -> dict[str, Any]:
    from .worker import is_active

    data = {
        "kind": r.kind or "delivery", "cost_estimated": bool(r.cost_estimated), "created_by": r.created_by,
        "active": is_active(r),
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
        "playbook": (n.params or {}).get("playbook"),
        "playbook_source": (n.params or {}).get("playbook_source"),
        "done_when": (n.params or {}).get("done_when") or [],
        "instructions": n.instructions if n.handler == "agent" else "",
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
                 "status": a.status, "comment": a.comment, "created_at": a.created_at.isoformat(),
                 "round": a.round or 1, "decided_by": a.decided_by, "evidence": a.evidence or {}}
                for a in approvals
            ],
        }


def create_ops_run(run_id: int, op: str, environment: str, tag: str | None, actor: str) -> dict[str, Any]:
    """Rollback or destroy an environment of a delivered product (enterprise.md §5)."""
    from .graph.compiler import compile_ops, environments

    with session_scope() as s:
        source = s.get(Run, run_id)
        if source is None:
            raise ServiceError("Run not found")
        project = s.get(Project, source.project_id)
        if project is None:  # explicit: asserts vanish under python -O
            raise RuntimeError("internal invariant failed: project is not None")
        intake = dict(project.intake or {})
        harness_id, budget = source.harness, source.budget_usd
    cloud = packs.get_cloud(intake.get("deploy_target", "local"))
    org = packs.get_org_profile(project.org_profile)
    if environment not in environments(org, cloud):
        raise ServiceError(f"Unknown environment '{environment}' (have: {', '.join(environments(org, cloud))})")
    if op == "rollback":
        tags = workspace.git(Path(project.workspace_path), "tag", "--list", "v*", check=False).stdout.split()
        if tag not in tags:
            raise ServiceError(f"Release tag '{tag}' not found (have: {', '.join(tags) or 'none'})")
    readiness = next((c for c in capabilities().get("clouds", []) if c["id"] == cloud["id"]), None)
    if harness_id != "simulated" and not (readiness and readiness["ready"]):
        raise ServiceError(f"{cloud['name']} is not ready: {readiness['note'] if readiness else 'worker offline'}")
    try:
        nodes = compile_ops(op, environment, cloud, project.slug, packs.get_stack(project.stack), tag, org=org)
    except ValueError as exc:
        raise ServiceError(str(exc)) from exc
    with session_scope() as s:
        run = Run(project_id=project.id, harness=harness_id, autonomy="L3", budget_usd=min(budget, 50.0),
                  max_parallel=1, dot=to_dot(nodes, f"{op} {environment}", min(budget, 50.0)), work_ref="main",
                  kind="ops", created_by=actor)
        s.add(run)
        s.flush()
        for spec in nodes:
            s.add(Node(run_id=run.id, key=spec.key, title=spec.title, wave=spec.wave, lane=spec.lane, role=spec.role,
                       handler=spec.handler, tier=spec.tier, check=spec.check, approver=spec.approver,
                       required=spec.required, depends_on=spec.depends_on, owns=spec.owns,
                       instructions=spec.instructions, params=spec.params,
                       max_attempts=1 if spec.handler != "agent" else 2))
        new_id = run.id
    emit_event(new_id, f"Ops run: {op} {environment}{' to ' + tag if tag else ''} (requested by {actor})")
    audit.record(actor, f"ops.{op}", f"run:{new_id}", {"environment": environment, "tag": tag, "from_run": run_id})
    return {"run_id": new_id}
