"""Chargeback: what each organisation, cost centre and project spent on AI delivery, per month."""

from __future__ import annotations

import csv
import io
from datetime import UTC, datetime
from typing import Any

from sqlalchemy import select

from .db import session_scope
from .models import Project, Run


def report(month: str, tenant: str | None) -> list[dict[str, Any]]:
    start = datetime.strptime(month, "%Y-%m").replace(tzinfo=UTC)
    end = start.replace(year=start.year + (start.month == 12), month=start.month % 12 + 1)
    rows: dict[tuple[str, str, str, str], dict[str, Any]] = {}
    with session_scope() as s:
        q = select(Run, Project).join(Project, Project.id == Run.project_id).where(Run.created_at >= start,
                                                                                    Run.created_at < end)
        if tenant:
            q = q.where(Project.tenant == tenant)
        for run, project in s.execute(q):
            intake = project.intake or {}
            key = (project.tenant, intake.get("cost_center") or project.org_profile, project.name, run.harness)
            row = rows.setdefault(key, {"tenant": key[0], "cost_center": key[1], "project": key[2],
                                        "harness": key[3], "runs": 0, "spent_usd": 0.0, "budget_usd": 0.0})
            row["runs"] += 1
            row["spent_usd"] = round(row["spent_usd"] + float(run.spent_usd or 0), 4)
            row["budget_usd"] = round(row["budget_usd"] + float(run.budget_usd or 0), 2)
    return sorted(rows.values(), key=lambda r: (-r["spent_usd"], r["project"]))


def to_csv(rows: list[dict[str, Any]]) -> str:
    out = io.StringIO()
    writer = csv.DictWriter(out, fieldnames=["tenant", "cost_center", "project", "harness", "runs", "spent_usd",
                                             "budget_usd"])
    writer.writeheader()
    writer.writerows(rows)
    return out.getvalue()
