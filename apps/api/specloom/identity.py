"""Agent identities (docs/specs/enterprise.md §Identities).

Agents never act as a person. Three identities, narrowest first:
    model only   every task: just the model key
    deploy       deploy / rollback / destroy tasks: DEPLOY_<cloud credential> (a service principal scoped to the
                 product's resource group / account; created by the infra team)
    admin        a task that needs more (creating a landing zone, a role assignment): ADMIN_<credential>, only when
                 an architect or admin recorded an approved Decision in the product ledger for exactly this task
"""

from __future__ import annotations

from pathlib import Path

from . import governance


def admin_granted(product_dir: Path | str, run_id: int | None, node_key: str) -> bool:
    for entry in governance.entries(product_dir):
        detail = entry.get("detail") or {}
        if (entry.get("kind") == "decision" and entry.get("status") == "approved"
                and detail.get("identity") == "admin" and detail.get("node") == node_key
                and detail.get("run") == run_id):
            return True
    return False


def grant_admin(product_dir: Path | str, run_id: int, node_key: str, actor: str, reason: str) -> str:
    return governance.append(product_dir, "decision", f"Admin identity granted for {node_key}", status="approved",
                             actor=actor, run_id=run_id,
                             detail={"identity": "admin", "node": node_key, "run": run_id, "reason": reason})
