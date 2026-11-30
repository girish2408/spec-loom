"""For delivery leaders (docs/specs/delivery.md): portfolio + DORA, delivery board, estimates for bids, editing spec
artifacts with targeted re-runs, and the client sign-off pack."""

from __future__ import annotations

import os
import re
import statistics
from datetime import UTC, datetime, timedelta
from io import BytesIO
from pathlib import Path
from typing import Any

from sqlalchemy import select

from . import evidence, governance, workspace
from .db import session_scope
from .models import Approval, Node, Project, Run

WINDOW_DAYS = 90


def _dt(value: str) -> datetime:
    d = datetime.fromisoformat(value)
    return d if d.tzinfo else d.replace(tzinfo=UTC)


# ---------------------------------------------------------------------------- portfolio / DORA


def dora(product_path: str, now: datetime | None = None) -> dict[str, Any]:
    """The four DORA keys from the ledger and runs (last 90 days)."""
    now = now or datetime.now(UTC)
    since = now - timedelta(days=WINDOW_DAYS)
    entries = [e for e in governance.entries(product_path) if _dt(e["created_at"]) >= since]
    releases = [e for e in entries if e["kind"] == "release"]
    proposed: dict[str, datetime] = {}
    lead: list[float] = []
    for e in entries:
        if e["kind"] != "change_request":
            continue
        if e["status"] == "proposed":
            proposed.setdefault(e["ref"], _dt(e["created_at"]))
        elif e["status"] == "delivered" and e["ref"] in proposed:
            lead.append((_dt(e["created_at"]) - proposed[e["ref"]]).total_seconds() / 3600)
    failures = [e for e in entries if e["kind"] == "ops" or (e["kind"] == "change_request" and e["status"] == "failed")]
    restore: list[float] = []
    for f in failures:
        nxt = next((r for r in releases if _dt(r["created_at"]) > _dt(f["created_at"])), None)
        if nxt:
            restore.append((_dt(nxt["created_at"]) - _dt(f["created_at"])).total_seconds() / 3600)
    weeks = WINDOW_DAYS / 7
    return {
        "deployments_per_week": round(len(releases) / weeks, 2),
        "lead_time_hours_median": round(statistics.median(lead), 1) if lead else None,
        "change_failure_rate": round(len(failures) / len(releases), 2) if releases else None,
        "time_to_restore_hours_median": round(statistics.median(restore), 1) if restore else None,
        "releases": len(releases), "changes_delivered": len(lead),
    }


def portfolio(tenant: str | None) -> dict[str, Any]:
    with session_scope() as s:
        q = select(Project)
        if tenant:
            q = q.where(Project.tenant == tenant)
        projects = list(s.scalars(q))
        by_path: dict[str, dict[str, Any]] = {}
        for p in projects:
            row = by_path.setdefault(p.workspace_path, {"product": p.name, "path": p.workspace_path,
                                                        "tenant": p.tenant, "runs": 0, "cost_usd": 0.0,
                                                        "active": 0, "failed": 0, "last_run": None})
            for r in s.scalars(select(Run).where(Run.project_id == p.id)):
                row["runs"] += 1
                row["cost_usd"] = round(row["cost_usd"] + float(r.spent_usd or 0), 2)
                row["active"] += r.status in ("running", "waiting")
                row["failed"] += r.status == "failed"
                stamp = (r.finished_at or r.created_at).isoformat()
                row["last_run"] = max(filter(None, [row["last_run"], stamp]))
    products = []
    for row in by_path.values():
        products.append({**row, "dora": dora(row["path"])})
    total = {"products": len(products), "cost_usd": round(sum(p["cost_usd"] for p in products), 2),
             "active_runs": sum(p["active"] for p in products),
             "deployments_per_week": round(sum(p["dora"]["deployments_per_week"] for p in products), 2)}
    return {"window_days": WINDOW_DAYS, "total": total,
            "products": sorted(products, key=lambda p: p["last_run"] or "", reverse=True)}


def board(product_path: str) -> dict[str, Any]:
    """Programme / release view: CRs by status, grouped by release (or the month they were raised = sprint proxy)."""
    crs = governance.change_requests(product_path)
    columns: dict[str, list[dict[str, Any]]] = {s: [] for s in ("proposed", "approved", "in_progress", "delivered",
                                                                "rejected", "failed", "cancelled")}
    for cr in crs:
        detail = cr.get("detail") or {}
        release = detail.get("release") or detail.get("sprint") or str(cr.get("raised_at", ""))[:7]
        columns.setdefault(cr["status"], []).append({**cr, "release": release})
    releases = sorted({c["release"] for col in columns.values() for c in col}, reverse=True)
    return {"columns": columns, "releases": releases}


# ---------------------------------------------------------------------------- estimation (bids)

TIER_USD = {"frontier": 1.50, "standard": 0.80, "cheap": 0.10}
LOOP_FACTOR = 1.35          # average task loops observed in benchmarks (re-calibrated from retros)
APPROVAL_WAIT_H = 4.0       # business hours a human typically takes per approval


def estimate(nodes: list[Any]) -> dict[str, Any]:
    from .runner import scheduler

    view = scheduler.plan(nodes)
    agents = [n for n in nodes if n.handler == "agent"]
    approvals = [n for n in nodes if n.handler == "approval" and n.required]
    humans = [n for n in nodes if n.handler == "wait" and (n.params or {}).get("wait") == "human"]
    ai_cost = sum(TIER_USD.get(n.tier, 0.8) for n in agents) * LOOP_FACTOR
    phases: dict[int, dict[str, Any]] = {}
    for n in nodes:
        ph = phases.setdefault(n.wave, {"wave": n.wave, "tasks": 0, "agent_hours": 0.0, "approvals": 0})
        ph["tasks"] += 1
        ph["agent_hours"] = round(ph["agent_hours"] + (scheduler.estimate(n) if n.handler == "agent" else 0), 2)
        ph["approvals"] += n.handler == "approval" and n.required
    calendar_h = view["remaining_hours"] + APPROVAL_WAIT_H * len(approvals)
    human_h = sum(scheduler.estimate(n) for n in humans) + 0.75 * len(approvals)
    return {
        "tasks": len(nodes), "agent_tasks": len(agents), "approvals": len(approvals), "human_tasks": len(humans),
        "critical_path_hours": view["remaining_hours"],
        "calendar_days": round(calendar_h / 8, 1),
        "ai_cost_usd": round(ai_cost, 2), "ai_cost_range_usd": [round(ai_cost * 0.7, 2), round(ai_cost * 1.8, 2)],
        "human_review_hours": round(human_h, 1),
        "phases": [phases[w] for w in sorted(phases)],
        "assumptions": [f"{LOOP_FACTOR} loops per task on average", f"{APPROVAL_WAIT_H} h per approval",
                        "8 working hours per day", "model prices per tier as configured"],
    }


# ---------------------------------------------------------------------------- edit spec artifacts, re-run affected

EDITABLE = ("docs/spec/",)
SAFE_REL = re.compile(r"^docs/spec/(?:[A-Za-z0-9_-][A-Za-z0-9._-]*/)*[A-Za-z0-9_-][A-Za-z0-9._-]*$")


def _spec_target(product: Path, rel: str) -> Path:
    """The file to write, guaranteed to be inside <product>/docs/spec (no traversal, no symlink escape)."""
    if not SAFE_REL.match(rel) or ".." in rel.split("/"):
        raise PermissionError("Only files under docs/spec/ can be edited here")
    root = os.path.realpath(os.path.join(str(product), "docs", "spec"))
    full = os.path.realpath(os.path.join(root, rel[len("docs/spec/"):]))
    if not full.startswith(root + os.sep):
        raise PermissionError("Only files under docs/spec/ can be edited here")
    return Path(full)


def edit_artifact(run_id: int, rel: str, content: str, actor: str) -> dict[str, Any]:
    if not rel.startswith(EDITABLE) or ".." in rel or rel.endswith("baseline.json") or not SAFE_REL.match(rel):
        raise PermissionError("Only files under docs/spec/ can be edited here")
    with session_scope() as s:
        run = s.get(Run, run_id)
        project = s.get(Project, run.project_id) if run else None
        if run is None or project is None:
            raise KeyError(run_id)
        product = Path(project.workspace_path)
        ref = run.work_ref or "main"
    base = governance.read_baseline(product) or {}
    if rel in (base.get("files") or {}):
        raise PermissionError(f"{rel} is part of the frozen requirements baseline: raise a change request instead")
    workspace.assert_isolated(product)
    target = _spec_target(product, rel)
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(content, encoding="utf-8")
    workspace.git(product, "add", rel)
    workspace.git(product, "commit", "-m", f"docs: edit {rel} in the portal ({actor})", check=False)
    stale = evidence.stale_tasks(run_id, product)
    reopened = reopen_downstream(run_id, [t["key"] for t in stale])
    governance.append(product, "decision", f"Edited {rel} in the portal", status="accepted", actor=actor,
                      run_id=run_id, detail={"file": rel, "reopened": reopened, "ref": ref})
    return {"file": rel, "stale": [t["key"] for t in stale], "reopened": reopened}


def reopen_downstream(run_id: int, keys: list[str]) -> list[str]:
    """Stale tasks and everything that depends on them go back to pending; nothing else re-runs."""
    if not keys:
        return []
    with session_scope() as s:
        nodes = {n.key: n for n in s.scalars(select(Node).where(Node.run_id == run_id))}
        todo, seen = list(keys), set()
        while todo:
            key = todo.pop()
            if key in seen or key not in nodes:
                continue
            seen.add(key)
            todo += [n.key for n in nodes.values() if key in (n.depends_on or [])]
        for key in seen:
            node = nodes[key]
            if node.status in ("passed", "failed", "skipped"):
                node.status, node.attempts = "pending", 0
        run = s.get(Run, run_id)
        if run and run.status in ("passed", "failed"):
            run.status = "paused"
    return sorted(seen)


# ---------------------------------------------------------------------------- client sign-off pack (Word)


def signoff_docx(run_id: int) -> bytes:
    from docx import Document
    from docx.shared import Pt

    from . import stories as story_mod

    with session_scope() as s:
        run = s.get(Run, run_id)
        project = s.get(Project, run.project_id) if run else None
        if run is None or project is None:
            raise KeyError(run_id)
        nodes = list(s.scalars(select(Node).where(Node.run_id == run_id)))
        approvals = list(s.scalars(select(Approval).where(Approval.run_id == run_id).order_by(Approval.id)))
        product = Path(project.workspace_path)
        info = {"name": project.name, "status": run.status, "framework": run.framework_version or "",
                "spent": run.spent_usd, "finished": (run.finished_at or datetime.now(UTC)).strftime("%d %b %Y")}
        gates = [(n.title, n.status, (n.summary or "").splitlines()[0][:150] if n.summary else "")
                 for n in nodes if n.handler == "gate"]
        appr = [(a.title, a.status, a.decided_by or "", a.decided_at.strftime("%d %b %Y %H:%M") if a.decided_at
                 else "", a.comment or "") for a in approvals]
        waits = [n for n in nodes if n.handler == "wait"]
    doc = Document()
    doc.styles["Normal"].font.size = Pt(10.5)
    doc.add_heading(f"{info['name']} — delivery sign-off", 0)
    doc.add_paragraph(f"Run {run_id} · status {info['status']} · {info['finished']} · framework {info['framework']}")

    doc.add_heading("1. Scope delivered", 1)
    prd = story_mod.load(product)
    e2e = product / "tests" / "e2e"
    corpus = "\n".join(p.read_text("utf-8", errors="ignore") for p in e2e.rglob("*") if p.is_file()) \
        if e2e.exists() else ""
    table = doc.add_table(rows=1, cols=4)
    table.style = "Light Grid Accent 1"
    for cell, text in zip(table.rows[0].cells, ("Story", "Feature", "Title", "End-to-end test"), strict=True):
        cell.text = text
    for st in (prd.stories if prd else []):
        row = table.add_row().cells
        row[0].text, row[1].text, row[2].text = st.id, st.feature, st.title
        row[3].text = "yes" if st.id in corpus else "MISSING"

    doc.add_heading("2. Test and quality evidence", 1)
    gt = doc.add_table(rows=1, cols=3)
    gt.style = "Light Grid Accent 1"
    for cell, text in zip(gt.rows[0].cells, ("Gate", "Result", "Detail"), strict=True):
        cell.text = text
    for title, status, detail in gates:
        row = gt.add_row().cells
        row[0].text, row[1].text, row[2].text = title, status, detail

    doc.add_heading("3. Best-practice conformance", 1)
    from . import practices

    conf = practices.read_report(product)
    if conf is None:
        doc.add_paragraph("No practice-conformance report for this product yet.")
    else:
        doc.add_paragraph(f"Score {conf['score'] if conf['score'] is not None else 'n/a'} / 100 — "
                          + ", ".join(f"{v} {k.replace('_', ' ')}" for k, v in conf["counts"].items())
                          + ". Required rules weigh 3, recommended 1; the full report is docs/quality/practices.md.")
        pt = doc.add_table(rows=1, cols=2)
        pt.style = "Light Grid Accent 1"
        pt.rows[0].cells[0].text, pt.rows[0].cells[1].text = "Practice pack", "Score"
        for pack_id, value in conf["by_pack"].items():
            row = pt.add_row().cells
            row[0].text, row[1].text = pack_id, "n/a" if value is None else str(value)
        for r in conf["results"]:
            if r["status"] in ("failed", "excluded"):
                doc.add_paragraph(f"{r['rule']} {r['title']}: {r['status']} — {r['detail'][:200]}",
                                  style="List Bullet")

    doc.add_heading("4. Security", 1)
    report = product / "docs" / "security" / "code-analysis.md"
    if report.is_file():
        for line in report.read_text("utf-8").splitlines():
            if line.startswith("| ") and not line.startswith("|---"):
                doc.add_paragraph(line.strip("| ").replace(" | ", " · "), style="List Bullet")
    else:
        doc.add_paragraph("No code-analysis report found for this run.")

    doc.add_heading("5. Approvals", 1)
    at = doc.add_table(rows=1, cols=5)
    at.style = "Light Grid Accent 1"
    for cell, text in zip(at.rows[0].cells, ("Approval", "Decision", "By", "When", "Comment"), strict=True):
        cell.text = text
    for row_data in appr:
        row = at.add_row().cells
        for i, value in enumerate(row_data):
            row[i].text = value

    doc.add_heading("6. Deviations and open items", 1)
    deviations = [e for e in governance.entries(product) if e["kind"] == "deviation"]
    for e in deviations:
        doc.add_paragraph(f"{e['ref']}: {e['title']} — {(e.get('detail') or {}).get('reason', '')}",
                          style="List Bullet")
    for w in waits:
        ev = (w.params or {}).get("evidence") or {}
        if ev.get("unproven"):
            doc.add_paragraph(f"{w.title}: confirmed manually, NOT proven by a check ({', '.join(ev['unproven'])})",
                              style="List Bullet")
    if not deviations and not any(((w.params or {}).get("evidence") or {}).get("unproven") for w in waits):
        doc.add_paragraph("None.")

    doc.add_heading("7. Sign-off", 1)
    doc.add_paragraph("By signing, the client accepts the scope in section 1 as delivered, subject to the open "
                      "items in section 6.")
    st = doc.add_table(rows=3, cols=4)
    st.style = "Table Grid"
    for cell, text in zip(st.rows[0].cells, ("Role", "Name", "Signature", "Date"), strict=True):
        cell.text = text
    st.rows[1].cells[0].text, st.rows[2].cells[0].text = "Client", "Delivery lead"
    out = BytesIO()
    doc.save(out)
    return out.getvalue()
