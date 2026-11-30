"""Run metrics and the retro protocol (docs/specs/governance.md §Measurement).

Where the time went, per run:
    agent time     tasks running (sum, and wall-clock)
    human time     approvals and review windows open, waiting for a person
    waiting time   tasks ready but not started (dependencies met, but no slot, a lock or the same files)
    feature time   per story: first task started -> last task finished
    estimate       estimate_h vs actual hours per task, and the error

Retro: when a run ends, docs/governance/retro-<run>.md records the metrics and checks the escalation rules. A rule
that fires becomes a framework proposal (evolution.py) so the lesson reaches the packs, not just this product.
"""

from __future__ import annotations

from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from sqlalchemy import select

from .db import session_scope
from .models import Approval, Node, Project, Run

ESCALATE = {
    "estimate_error_pct": 50.0,   # total actual vs estimate off by more than this
    "fix_loops_per_gate": 3,      # one gate needed more fix loops than this
    "human_wait_hours": 24.0,     # one approval waited longer than this
    "budget_used_pct": 80.0,      # spent more than this share of the budget
    "waiting_share_pct": 40.0,    # ready-but-not-started time more than this share of agent time
}


def _utc(value: datetime | None) -> datetime | None:
    if value is None:
        return None
    return value if value.tzinfo else value.replace(tzinfo=UTC)


def _hours(a: datetime | None, b: datetime | None) -> float:
    a, b = _utc(a), _utc(b)
    return max(0.0, (b - a).total_seconds() / 3600) if a and b else 0.0


def compute(run_id: int) -> dict[str, Any]:
    with session_scope() as s:
        run = s.get(Run, run_id)
        if run is None:
            raise KeyError(run_id)
        nodes = list(s.scalars(select(Node).where(Node.run_id == run_id)))
        approvals = list(s.scalars(select(Approval).where(Approval.run_id == run_id)))
        by_key = {n.key: n for n in nodes}
        tasks, waiting_total, agent_total, est_total, act_total = [], 0.0, 0.0, 0.0, 0.0
        for n in nodes:
            actual = _hours(n.started_at, n.finished_at)
            finished = [t for d in n.depends_on if d in by_key and (t := _utc(by_key[d].finished_at)) is not None]
            ready_at = max(finished) if finished else _utc(run.started_at)
            waited = _hours(ready_at, n.started_at) if n.started_at and ready_at else 0.0
            estimate = float((n.params or {}).get("estimate_h") or 0.0)
            if n.handler == "agent" and n.finished_at:
                agent_total += actual
                waiting_total += waited
                est_total += estimate
                act_total += actual
            tasks.append({"key": n.key, "handler": n.handler, "status": n.status, "estimate_h": estimate,
                          "actual_h": round(actual, 3), "waited_h": round(waited, 3),
                          "loops": int((n.params or {}).get("loops_used") or 0), "cost_usd": round(n.cost_usd, 4)})
        human = [{"key": a.node_key, "round": a.round, "hours": round(_hours(a.created_at, a.decided_at or
                                                                              datetime.now(UTC)), 3),
                  "status": a.status} for a in approvals]
        stories: dict[str, list[Node]] = {}
        for n in nodes:
            if sid := (n.params or {}).get("story"):
                stories.setdefault(str(sid), []).append(n)
        feature_time: dict[str, float] = {}
        for sid, ns in stories.items():
            starts = [t for x in ns if (t := _utc(x.started_at)) is not None]
            ends = [t for x in ns if (t := _utc(x.finished_at)) is not None]
            feature_time[sid] = round(_hours(min(starts), max(ends)), 3) if starts and ends else 0.0
        wall = _hours(run.started_at, run.finished_at or datetime.now(UTC))
        loops_by_gate = {n.key: int((n.params or {}).get("loops_used") or 0) for n in nodes if n.handler == "gate"}
        return {
            "run_id": run_id, "status": run.status, "wall_clock_h": round(wall, 3),
            "agent_h": round(agent_total, 3), "human_h": round(sum(float(h["hours"] or 0) for h in human), 3),
            "waiting_h": round(waiting_total, 3),
            "estimate_h": round(est_total, 3), "actual_h": round(act_total, 3),
            "estimate_error_pct": round(100 * (act_total - est_total) / est_total, 1) if est_total else None,
            "cost_usd": round(run.spent_usd, 4), "budget_usd": run.budget_usd,
            "budget_used_pct": round(100 * run.spent_usd / run.budget_usd, 1) if run.budget_usd else None,
            "fix_loops": sum(loops_by_gate.values()), "loops_by_gate": {k: v for k, v in loops_by_gate.items() if v},
            "feature_time_h": feature_time, "approvals": human, "tasks": tasks,
        }


def escalations(m: dict[str, Any]) -> list[str]:
    out = []
    if m["estimate_error_pct"] is not None and abs(m["estimate_error_pct"]) > ESCALATE["estimate_error_pct"]:
        out.append(f"Estimates were off by {m['estimate_error_pct']}% (limit ±{ESCALATE['estimate_error_pct']}%): "
                   "re-calibrate estimate_h for the playbooks involved")
    for gate, loops in m["loops_by_gate"].items():
        if loops > ESCALATE["fix_loops_per_gate"]:
            out.append(f"{gate} needed {loops} fix loops (limit {ESCALATE['fix_loops_per_gate']}): tighten the "
                       "playbooks that feed it")
    for a in m["approvals"]:
        if a["hours"] > ESCALATE["human_wait_hours"]:
            out.append(f"Approval {a['key']} waited {a['hours']:.1f} h (limit {ESCALATE['human_wait_hours']:.0f} h): "
                       "add a delegate approver or a review window")
    if m["budget_used_pct"] is not None and m["budget_used_pct"] > ESCALATE["budget_used_pct"]:
        out.append(f"Used {m['budget_used_pct']}% of the budget (limit {ESCALATE['budget_used_pct']}%)")
    if m["agent_h"] and 100 * m["waiting_h"] / m["agent_h"] > ESCALATE["waiting_share_pct"]:
        out.append(f"Tasks waited {m['waiting_h']:.2f} h for slots/locks vs {m['agent_h']:.2f} h of work: raise "
                   "max_parallel or split work packages")
    return out


def retro(run_id: int) -> tuple[Path | None, list[str]]:
    """Write the retro into the product and return (path, escalations)."""
    m = compute(run_id)
    with session_scope() as s:
        run = s.get(Run, run_id)
        project = s.get(Project, run.project_id) if run else None
        product = Path(project.workspace_path) if project else None
    rules = escalations(m)
    if product is None or not product.exists():
        return None, rules
    path = product / "docs" / "governance" / f"retro-run-{run_id}.md"
    path.parent.mkdir(parents=True, exist_ok=True)
    slow = sorted((t for t in m["tasks"] if t["handler"] == "agent"), key=lambda t: -t["actual_h"])[:5]
    lines = [f"# Retro — run {run_id} ({m['status']})", "",
             "| Measure | Value |", "|---|---|",
             f"| Wall clock | {m['wall_clock_h']:.2f} h |", f"| Agent time | {m['agent_h']:.2f} h |",
             f"| Human time (approvals) | {m['human_h']:.2f} h |", f"| Waiting for a slot / lock | {m['waiting_h']:.2f} h |",
             f"| Estimate vs actual | {m['estimate_h']:.2f} h vs {m['actual_h']:.2f} h "
             f"({m['estimate_error_pct'] if m['estimate_error_pct'] is not None else 'n/a'}%) |",
             f"| Cost | ${m['cost_usd']:.2f} of ${m['budget_usd']:.0f} |", f"| Fix loops | {m['fix_loops']} |", "",
             "## Slowest tasks", "", *[f"- {t['key']}: {t['actual_h']:.2f} h (estimate {t['estimate_h']} h)"
                                       for t in slow],
             "", "## Feature time per story", "",
             *([f"- {sid}: {h:.2f} h" for sid, h in sorted(m["feature_time_h"].items())]
               or ["- (no per-story tasks)"]),
             "", "## Escalations", "", *([f"- {r}" for r in rules] or ["- None: every measure within its limit."]),
             "", "## Protocol", "",
             "1. Read the escalations; each one is also a proposal on the Framework health page.",
             "2. Decide per escalation: change a playbook or estimate, change the Org Profile, or accept it.",
             "3. Record the decision in the ledger (Decision) so the next run starts from it."]
    path.write_text("\n".join(lines) + "\n", encoding="utf-8")
    return path, rules
