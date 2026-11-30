"""Trust in output: reproducibility, framework version stamps, quality metrics (docs/specs/trust.md).

stamp()     docs/governance/framework.json in every product: SpecLoom version, pack versions, playbook
            fingerprints, core-rules version, pinned models. Runs record it too (runs.framework_version).
upgrade()   what changed in the framework since a product was stamped, and what that means for work in flight
replay()    one ordered timeline of a run: tasks with prompt hash, model, playbook version and evidence; gates;
            approvals; events — enough to explain any result after the fact
quality()   per product: defect escape rate, human rework rate, code-quality score, real issues caught by reviewers
"""

from __future__ import annotations

import hashlib
import json
import re
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from sqlalchemy import select

from . import __version__, governance, packs, playbooks, workspace
from .db import session_scope
from .models import Approval, Event, Node, Project, Run

STAMP = "docs/governance/framework.json"


def current(org_id: str, guardrails_id: str, stack_id: str) -> dict[str, Any]:
    org = packs.get_org_profile(org_id)
    guard = packs.get_guardrails(guardrails_id)
    lib = playbooks.library(org)
    rules_path = packs._packs_dir() / "core-rules.yaml"
    rules = (rules_path.read_text("utf-8") if rules_path.is_file() else "")
    prints = {pid: playbooks.fingerprint(doc) for pid, doc in sorted(lib.playbooks.items())}
    data = {
        "specloom": __version__,
        "guardrails": {"id": guard.get("id"), "version": str(guard.get("version", ""))},
        "stack": stack_id, "org_profile": {"id": org.get("id"), "version": str(org.get("version", ""))},
        "core_rules": hashlib.sha256(rules.encode()).hexdigest()[:16],
        "playbooks": prints,
        "models_pinned": (org.get("models") or {}).get("pinned") or {},
    }
    data["fingerprint"] = hashlib.sha256(json.dumps(data, sort_keys=True).encode()).hexdigest()[:12]
    return data


def label(stamp: dict[str, Any]) -> str:
    return f"{stamp['specloom']}+{stamp['fingerprint']}"


def stamp(product_dir: Path, org_id: str, guardrails_id: str, stack_id: str) -> dict[str, Any]:
    data = {**current(org_id, guardrails_id, stack_id), "stamped_at": datetime.now(UTC).isoformat()}
    path = product_dir / STAMP
    history = []
    if path.is_file():
        try:
            old = json.loads(path.read_text("utf-8"))
            history = [*old.get("history", []), {k: old.get(k) for k in ("specloom", "fingerprint", "stamped_at")}]
        except json.JSONDecodeError:
            history = []
    data["history"] = history[-20:]
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(data, indent=2) + "\n", encoding="utf-8")
    return data


def upgrade(product_dir: Path, org_id: str, guardrails_id: str, stack_id: str) -> dict[str, Any]:
    path = product_dir / STAMP
    if not path.is_file():
        return {"stamped": None, "changes": [], "advice": "Not stamped yet: the next run stamps it."}
    old = json.loads(path.read_text("utf-8"))
    new = current(org_id, guardrails_id, stack_id)
    changes = []
    if old.get("specloom") != new["specloom"]:
        changes.append(f"SpecLoom {old.get('specloom')} → {new['specloom']} (read the CHANGELOG upgrade notes)")
    for key in ("guardrails", "org_profile"):
        if (old.get(key) or {}).get("version") != new[key]["version"]:
            changes.append(f"{key} {new[key]['id']} {(old.get(key) or {}).get('version')} → {new[key]['version']}")
    if old.get("core_rules") != new["core_rules"]:
        changes.append("core rules changed")
    changed = sorted(p for p, f in new["playbooks"].items() if (old.get("playbooks") or {}).get(p) not in (None, f))
    added = sorted(set(new["playbooks"]) - set(old.get("playbooks") or {}))
    if changed:
        changes.append(f"playbooks changed: {', '.join(changed)}")
    if added:
        changes.append(f"new playbooks: {', '.join(added)}")
    advice = ("Up to date." if not changes else
              "Runs already in flight keep the versions they were compiled with (instructions are frozen per task). "
              "New change requests use the current framework; re-run the security and test gates on the next CR so "
              "stricter rules apply to the whole product, and the next run re-stamps it.")
    return {"stamped": label(old) if "fingerprint" in old else None, "current": label(new), "changes": changes,
            "advice": advice}


def replay(run_id: int) -> dict[str, Any]:
    with session_scope() as s:
        run = s.get(Run, run_id)
        if run is None:
            raise KeyError(run_id)
        nodes = list(s.scalars(select(Node).where(Node.run_id == run_id)))
        approvals = list(s.scalars(select(Approval).where(Approval.run_id == run_id)))
        events = list(s.scalars(select(Event).where(Event.run_id == run_id).order_by(Event.seq)))
        timeline: list[dict[str, Any]] = []
        for n in nodes:
            p = n.params or {}
            if n.started_at:
                timeline.append({"at": n.started_at.isoformat(), "kind": "task.start", "key": n.key,
                                 "handler": n.handler, "harness": p.get("harness_used"), "model": p.get("model"),
                                 "playbook": p.get("playbook"), "playbook_version": p.get("playbook_version"),
                                 "prompt_sha256": p.get("prompt_sha256")})
            if n.finished_at:
                timeline.append({"at": n.finished_at.isoformat(), "kind": f"task.{n.status}", "key": n.key,
                                 "summary": (n.summary or "")[:400], "loops": p.get("loops_used", 0),
                                 "evidence_commit": (p.get("evidence") or {}).get("commit")})
        for a in approvals:
            timeline.append({"at": a.created_at.isoformat(), "kind": "approval.asked", "key": a.node_key,
                             "round": a.round})
            if a.decided_at:
                timeline.append({"at": a.decided_at.isoformat(), "kind": f"approval.{a.status}", "key": a.node_key,
                                 "by": a.decided_by, "comment": a.comment})
        timeline.sort(key=lambda e: e["at"])
        return {"run_id": run_id, "framework_version": run.framework_version, "base_commit": run.base_commit,
                "harness": run.harness, "status": run.status, "timeline": timeline,
                "events": [{"seq": e.seq, "at": e.created_at.isoformat(), "level": e.level, "node": e.node_key,
                            "message": e.message} for e in events]}


# ---------------------------------------------------------------------------- quality


def _sarif_counts(product: Path) -> dict[str, int]:
    counts = {"high": 0, "medium": 0, "low": 0}
    report = product / "docs" / "security" / "code-analysis.md"
    if report.is_file():
        for sev in re.findall(r"^- \[[\w.-]+ (critical|error|high|warning|medium|low|note|info)\]",
                              report.read_text("utf-8", errors="ignore"), re.M):
            counts["high" if sev in ("critical", "error", "high") else "medium" if sev in ("warning", "medium")
                   else "low"] += 1
    return counts


def _kloc(product: Path) -> float:
    lines = 0
    for path in product.rglob("*"):
        if path.is_file() and path.suffix in {".py", ".ts", ".tsx", ".js", ".java", ".cs", ".go", ".kt"} and not (
                {"node_modules", ".git", "dist", "build", ".venv"} & set(path.relative_to(product).parts)):
            try:
                lines += path.read_text("utf-8", errors="ignore").count("\n")
            except OSError:
                continue
    return max(lines / 1000, 0.1)


def quality(product_path: str) -> dict[str, Any]:
    product = Path(product_path)
    entries = governance.entries(product)
    first_release = next((e["created_at"] for e in entries if e["kind"] == "release"), None)
    bugs_after = [e for e in entries if e["kind"] == "change_request" and e["status"] == "proposed"
                  and (e.get("detail") or {}).get("change_type") == "bug"
                  and first_release and e["created_at"] > first_release]
    from . import stories as story_mod

    prd = story_mod.load(product)
    delivered = len(prd.stories) if prd else 0
    log = workspace.git(product, "log", "--format=%an%x09%ae", "--no-merges", check=False).stdout.splitlines()
    ours = workspace._GIT_ENV["GIT_AUTHOR_EMAIL"]
    human = [line for line in log if line.split("\t")[-1] != ours]
    counts = _sarif_counts(product)
    kloc = _kloc(product)
    score = max(0.0, round(100 - (10 * counts["high"] + 3 * counts["medium"] + 0.5 * counts["low"]) / kloc, 1))
    with session_scope() as s:
        project_ids = [p.id for p in s.scalars(select(Project).where(Project.workspace_path == str(product)))]
        run_ids = list(s.scalars(select(Run.id).where(Run.project_id.in_(project_ids)))) if project_ids else []
        review_nodes = list(s.scalars(select(Node).where(Node.run_id.in_(run_ids), Node.check == "review_verdict"))) \
            if run_ids else []
        caught = sum(int((n.params or {}).get("loops_used") or 0) for n in review_nodes)
    return {
        "product": product.name,
        "defect_escape_rate": round(len(bugs_after) / delivered, 3) if delivered else None,
        "bugs_after_release": len(bugs_after), "stories_delivered": delivered,
        "human_rework_rate": round(len(human) / len(log), 3) if log else None,
        "human_commits": len(human), "total_commits": len(log),
        "code_quality_score": score, "findings": counts, "kloc": round(kloc, 1),
        "issues_caught_by_review": caught,
    }
