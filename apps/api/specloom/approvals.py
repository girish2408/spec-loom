"""Deciding approvals: one place for the rules, used by the portal, the API and chat (Slack) buttons.

- role: the approver role of the gate (admin always passes), or an active delegation of that role
- segregation of duties: whoever started a run cannot approve its change request, merge or release
  (Org Profile `segregation_of_duties`, default on for change_request, feature_merge, release)
- a comment is required for anything but approval; every decision is audited and written to the ledger
"""

from __future__ import annotations

from datetime import UTC, datetime
from typing import Any

from sqlalchemy import select

from . import audit, governance, tenancy
from .auth import Principal
from .db import session_scope
from .models import Approval, Delegation, Node, Project, Run

SOD_GATES = {"a.cr": "change_request", "a.merge": "feature_merge", "a.release": "release",
             "a.replatform": "change_request"}
DEFAULT_SOD = ["change_request", "feature_merge", "release"]


class Refusal(Exception):
    def __init__(self, status: int, message: str) -> None:
        super().__init__(message)
        self.status = status


def delegated(who: Principal, role: str) -> str | None:
    """The person who delegated `role` to `who`, if a delegation is active now."""
    with session_scope() as s:
        row = s.scalar(select(Delegation).where(Delegation.to_subject == who.subject, Delegation.role == role,
                                                Delegation.tenant == who.tenant,
                                                Delegation.until > datetime.now(UTC)))
        return row.from_subject if row else None


def _sod_gates(project: Project | None) -> list[str]:
    from . import packs

    try:
        org = packs.get_org_profile((project.org_profile if project else None) or "default")
    except packs.PackError:
        return DEFAULT_SOD
    value = org.get("segregation_of_duties", DEFAULT_SOD)
    return list(value) if isinstance(value, list) else (DEFAULT_SOD if value else [])


def decide(approval_id: int, decision: str, comment: str | None, who: Principal, via: str = "portal") -> dict[str, Any]:
    if decision not in ("approved", "changes_requested", "rejected"):
        raise Refusal(422, "Unknown decision")
    if decision != "approved" and not (comment or "").strip():
        raise Refusal(422, "A comment is required when requesting changes or rejecting")
    on_behalf: str | None = None
    with session_scope() as s:
        appr = s.get(Approval, approval_id)
        if appr is None or not who.can_see(tenancy.run_tenant(appr.run_id)):
            raise Refusal(404, "Approval not found")
        if not who.has(appr.approver_role):
            on_behalf = delegated(who, appr.approver_role)
            if on_behalf is None:
                raise Refusal(403, f"Only '{appr.approver_role}' (or admin, or a delegate) can decide this approval")
        if appr.status != "pending":
            raise Refusal(409, f"Already {appr.status}")
        run = s.get(Run, appr.run_id)
        project = s.get(Project, run.project_id) if run else None
        gate = SOD_GATES.get(appr.node_key)
        if (gate and who.mode != "none" and gate in _sod_gates(project) and run and run.created_by
                and run.created_by.lower() == who.subject.lower() and decision == "approved"):
            raise Refusal(403, "Segregation of duties: you started this run, so someone else must approve its "
                               f"{gate.replace('_', ' ')}")
        node = s.scalar(select(Node).where(Node.run_id == appr.run_id, Node.key == appr.node_key))
        if decision == "changes_requested" and not (node and (node.params or {}).get("fix_targets")):
            raise Refusal(422, "This approval cannot send work back; approve or reject it")
        appr.status, appr.comment, appr.decided_by = decision, comment, who.subject
        appr.decided_at = datetime.now(UTC)
        run_id, title, node_key, rnd = appr.run_id, appr.title, appr.node_key, appr.round
        product_dir = project.workspace_path if project else None
        cr_ref = (project.intake or {}).get("cr_ref") if project else None
    from .integrations import emit
    from .runner import emit_event

    label = {"approved": "Approved", "changes_requested": "Changes requested", "rejected": "Rejected"}[decision]
    by = who.subject + (f" (delegate of {on_behalf})" if on_behalf else "") + (f" via {via}" if via != "portal" else "")
    emit_event(run_id, f"{label} by {by}: {title}{' — ' + comment if comment else ''}",
               "info" if decision == "approved" else "warn")
    audit.record(who.subject, f"approval.{decision}", f"run:{run_id}",
                 {"approval": approval_id, "title": title, "comment": comment, "on_behalf_of": on_behalf, "via": via})
    if product_dir:
        governance.append(product_dir, "decision", f"{label}: {title}", status=decision, actor=who.subject,
                          run_id=run_id, detail={"approval": approval_id, "node": node_key, "round": rnd,
                                                 "comment": comment, "on_behalf_of": on_behalf, "via": via})
        if node_key in ("a.cr", "a.replatform") and cr_ref and decision != "changes_requested":
            governance.cr_status(product_dir, cr_ref, "approved" if decision == "approved" else "rejected",
                                 actor=who.subject, run_id=run_id, note=comment or "")
    emit("approval.decided", {"approval": approval_id, "run_id": run_id, "decision": decision, "by": who.subject,
                              "title": title}, tenancy.run_tenant(run_id) or "default")
    return {"ok": True, "run_id": run_id}
