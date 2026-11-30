"""Keeping SpecLoom current and letting it learn from its own runs (docs/specs/evolution.md).

freshness()  — packs and standards past their review date (the outside world moved on)
evidence()   — proposals from lessons, gate results and change requests (the inside world taught us something)
scan()       — upsert both as FrameworkProposal rows, deduplicated by signature
"""

from __future__ import annotations

import logging
from datetime import UTC, date, datetime, timedelta
from pathlib import Path
from typing import Any

import yaml
from sqlalchemy import func, select

from .db import session_scope
from .models import FrameworkProposal, LedgerEntry, Lesson, Node, Project, Run

log = logging.getLogger("specloom.evolution")

PROMOTE_OCCURRENCES = 3
ABSORB_APPLIED = 10
HOT_GATE_RATE = 0.30
HOT_GATE_SAMPLES = 5
GATE_WINDOW_RUNS = 50
CR_CHURN = 2.0
REQUIREMENT_PLAYBOOKS = ["T02", "T03", "T04"]


def _today() -> date:
    return datetime.now(UTC).date()


def _as_date(value: Any) -> date | None:
    if isinstance(value, datetime):
        return value.date()
    if isinstance(value, date):
        return value
    try:
        return date.fromisoformat(str(value))
    except (TypeError, ValueError):
        return None


def _packs_dir() -> Path:
    from .config import get_settings

    return get_settings().packs_dir


# ---------------------------------------------------------------------------- freshness


def freshness(today: date | None = None) -> dict[str, Any]:
    """Which packs and standards are due a review, and the tools SpecLoom pins."""
    today = today or _today()
    root = _packs_dir()
    packs = []
    for path in sorted((root / "guardrails").glob("*/pack.yaml")):
        data = yaml.safe_load(path.read_text("utf-8")) or {}
        reviewed = _as_date(data.get("reviewed"))
        every = int(data.get("review_every_days", 90))
        due = (reviewed + timedelta(days=every)) if reviewed else None
        packs.append({"id": data.get("id", path.parent.name), "version": str(data.get("version", "")),
                      "reviewed": reviewed.isoformat() if reviewed else None, "review_every_days": every,
                      "due": due.isoformat() if due else None, "overdue": due is None or due < today,
                      "path": str(path.relative_to(root.parent)) if root.parent in path.parents else str(path),
                      "standards": list(data.get("standards", []))})
    std_path = root / "standards.yaml"
    std = yaml.safe_load(std_path.read_text("utf-8")) if std_path.is_file() else {}
    std = std or {}
    checked = _as_date(std.get("checked"))
    every = int(std.get("review_every_days", 30))
    std_due = (checked + timedelta(days=every)) if checked else None
    return {
        "today": today.isoformat(),
        "packs": packs,
        "standards": {"checked": checked.isoformat() if checked else None, "review_every_days": every,
                      "due": std_due.isoformat() if std_due else None,
                      "overdue": std_due is None or std_due < today, "items": std.get("standards", []),
                      "tools": std.get("tools", [])},
    }


def _freshness_proposals(today: date | None = None) -> list[dict[str, Any]]:
    fresh = freshness(today)
    out = []
    for pack in fresh["packs"]:
        if pack["overdue"]:
            out.append({
                "signature": f"stale_pack:{pack['id']}:{pack['due']}", "kind": "stale_pack",
                "title": f"Review the {pack['id']} guardrail pack (due {pack['due'] or 'now'})",
                "rationale": f"Last reviewed {pack['reviewed'] or 'never'}; the pack asks for a review every "
                             f"{pack['review_every_days']} days. Standards and tools change: new OWASP/CWE editions, "
                             "new rule sets, new CVE classes.",
                "change": "Re-check every entry in `standards:` against packs/standards.yaml, review the "
                          "`security.toolchain` thresholds, then bump `version` and set `reviewed:` to today.",
                "targets": [pack["path"]], "evidence": {"reviewed": pack["reviewed"], "due": pack["due"]},
                "weight": 1.0})
    std = fresh["standards"]
    if std["overdue"]:
        out.append({
            "signature": f"stale_standards:{std['due']}", "kind": "stale_standards",
            "title": f"Check for new editions of the security standards (due {std['due'] or 'now'})",
            "rationale": f"packs/standards.yaml was last checked {std['checked'] or 'never'}.",
            "change": "For each standard, open its source and update `current` if a new edition is out; then "
                      "update the packs that cite it and set `checked:` to today. Tool pins are checked weekly by "
                      "the framework-health workflow.",
            "targets": ["packs/standards.yaml"], "evidence": {"checked": std["checked"]}, "weight": 1.0})
    return out


# ---------------------------------------------------------------------------- evidence from runs


def _lesson_proposals(s, tenant: str) -> list[dict[str, Any]]:
    out = []
    for lesson in s.scalars(select(Lesson).where(Lesson.tenant == tenant, Lesson.status == "active")):
        targets = [f"packs/playbooks/{p}" for p in (lesson.playbooks or [])]
        evidence = {"lesson": lesson.ref, "occurrences": lesson.occurrences, "recurrences": lesson.recurrences,
                    "times_applied": lesson.times_applied, "playbooks": lesson.playbooks}
        if lesson.recurrences >= 1 or lesson.occurrences >= PROMOTE_OCCURRENCES:
            why = (f"it happened again {lesson.recurrences} time(s) even though the lesson was in the prompt"
                   if lesson.recurrences else f"it has been seen {lesson.occurrences} times")
            out.append({
                "signature": f"promote_lesson:{lesson.ref}", "kind": "promote_lesson",
                "title": f"Make lesson {lesson.ref} a playbook rule: {lesson.title}",
                "rationale": f"A lesson is advice; {why}. A rule in the playbook is checked by the reviewer, and a "
                             "gate check (if it can be expressed as one) stops it for good.",
                "change": f"Add to `rules:` of {', '.join(lesson.playbooks) or 'the playbook'}:\n- {lesson.guidance}\n"
                          "If it can be checked automatically, add a policy rule or Semgrep rule to the guardrail "
                          "pack. Then retire the lesson.",
                "targets": targets, "evidence": evidence,
                "weight": float(lesson.occurrences + 3 * lesson.recurrences)})
        elif lesson.times_applied >= ABSORB_APPLIED and lesson.recurrences == 0:
            out.append({
                "signature": f"absorb_lesson:{lesson.ref}", "kind": "absorb_lesson",
                "title": f"Fold lesson {lesson.ref} into its playbook permanently",
                "rationale": f"Applied {lesson.times_applied} times with no recurrence: it works. Moving it into the "
                             "playbook keeps prompts short and the rule visible to everyone who reads the pack.",
                "change": f"Add the guidance to {', '.join(lesson.playbooks)} (`rules:` or `do:`), then retire "
                          f"the lesson:\n- {lesson.guidance}",
                "targets": targets, "evidence": evidence, "weight": float(lesson.times_applied)})
    return out


def gate_stats(s, tenant: str, window: int = GATE_WINDOW_RUNS) -> dict[str, dict[str, Any]]:
    """Per gate check over the last `window` finished runs: how often it failed first time, and who it sent back."""
    run_ids = list(s.scalars(
        select(Run.id).join(Project, Project.id == Run.project_id)
        .where(Project.tenant == tenant, Run.status.in_(("passed", "failed")))
        .order_by(Run.id.desc()).limit(window)))
    stats: dict[str, dict[str, Any]] = {}
    if not run_ids:
        return stats
    nodes = list(s.scalars(select(Node).where(Node.run_id.in_(run_ids))))
    playbook_of = {(n.run_id, n.key): (n.params or {}).get("playbook") for n in nodes}
    for n in nodes:
        if n.handler != "gate" or not n.check or n.status == "skipped" or n.status == "pending":
            continue
        params = n.params or {}
        st = stats.setdefault(n.check, {"runs": 0, "failed_first": 0, "loops": 0, "playbooks": {}})
        st["runs"] += 1
        loops = int(params.get("loops_used", 0) or 0)
        if loops or n.status == "failed":
            st["failed_first"] += 1
            st["loops"] += loops
            for target in params.get("fix_targets", []) or []:
                book = playbook_of.get((n.run_id, target))
                if book:
                    st["playbooks"][book] = st["playbooks"].get(book, 0) + 1
    for st in stats.values():
        st["rate"] = round(st["failed_first"] / st["runs"], 3) if st["runs"] else 0.0
    return stats


def _gate_proposals(s, tenant: str) -> list[dict[str, Any]]:
    out = []
    for check, st in gate_stats(s, tenant).items():
        if st["runs"] < HOT_GATE_SAMPLES or st["rate"] < HOT_GATE_RATE:
            continue
        books = sorted(st["playbooks"], key=lambda b: -st["playbooks"][b])[:4]
        out.append({
            "signature": f"hot_gate:{check}", "kind": "hot_gate",
            "title": f"The {check} gate fails first time in {round(st['rate'] * 100)}% of runs",
            "rationale": f"{st['failed_first']} of the last {st['runs']} runs needed fix loops ({st['loops']} in "
                         "total). Every loop costs time and money; the task that writes the code should get it "
                         "right before the gate looks.",
            "change": f"Tighten {', '.join(books) or 'the playbooks feeding this gate'}: add what this gate checks to "
                      "their `rules:` and `checks:`, and add a worked example. Look at the lessons raised by this "
                      "gate for the exact failures.",
            "targets": [f"packs/playbooks/{b}" for b in books], "evidence": st, "weight": st["rate"] * st["runs"]})
    return out


def _cr_proposals(s, tenant: str) -> list[dict[str, Any]]:
    rows = s.execute(select(LedgerEntry.product_path, LedgerEntry.kind, func.count())
                     .where(LedgerEntry.tenant == tenant, LedgerEntry.kind.in_(("baseline", "change_request")))
                     .group_by(LedgerEntry.product_path, LedgerEntry.kind)).all()
    per: dict[str, dict[str, int]] = {}
    for product, kind, count in rows:
        per.setdefault(product, {})[kind] = int(count)
    baselined = [p for p, k in per.items() if k.get("baseline")]
    if len(baselined) < 2:
        return []
    crs = sum(per[p].get("change_request", 0) for p in baselined)
    average = crs / len(baselined)
    if average < CR_CHURN:
        return []
    return [{
        "signature": "cr_churn", "kind": "cr_churn",
        "title": f"Requirements change a lot after sign-off ({average:.1f} change requests per product)",
        "rationale": f"{crs} change requests across {len(baselined)} baselined products. Each CR re-opens design, "
                     "build and tests; better questions before the baseline are cheaper.",
        "change": "Strengthen the requirement playbooks: more clarifying questions in T02, acceptance criteria for "
                  "every edge case in T03, and a 'what is out of scope' section the requester signs.",
        "targets": [f"packs/playbooks/{p}" for p in REQUIREMENT_PLAYBOOKS],
        "evidence": {"products": len(baselined), "change_requests": crs, "average": round(average, 2)},
        "weight": average}]


def evidence(tenant: str = "default") -> list[dict[str, Any]]:
    with session_scope() as s:
        return _lesson_proposals(s, tenant) + _gate_proposals(s, tenant) + _cr_proposals(s, tenant)


# ---------------------------------------------------------------------------- the queue


def _dict(p: FrameworkProposal) -> dict[str, Any]:
    return {"id": p.id, "tenant": p.tenant, "kind": p.kind, "title": p.title, "rationale": p.rationale,
            "change": p.change, "targets": p.targets, "evidence": p.evidence, "weight": p.weight,
            "status": p.status, "decided_by": p.decided_by, "note": p.note, "signature": p.signature,
            "created_at": p.created_at.isoformat(), "updated_at": p.updated_at.isoformat()}


def scan(tenant: str = "default", today: date | None = None) -> dict[str, int]:
    """Upsert proposals. Open ones are refreshed; a rejected one reopens only if its evidence doubled."""
    found = _freshness_proposals(today) + evidence(tenant)
    created = updated = reopened = 0
    stamp = datetime.now(UTC)
    with session_scope() as s:
        for item in found:
            row = s.scalar(select(FrameworkProposal).where(FrameworkProposal.tenant == tenant,
                                                           FrameworkProposal.signature == item["signature"]))
            if row is None:
                s.add(FrameworkProposal(tenant=tenant, created_at=stamp, updated_at=stamp, **item))
                created += 1
                continue
            if row.status == "open":
                for field in ("title", "rationale", "change", "targets", "evidence", "weight"):
                    setattr(row, field, item[field])
                row.updated_at = stamp
                updated += 1
            elif row.status == "rejected" and item["weight"] >= 2 * max(row.weight, 0.5):
                row.status, row.note = "open", f"Reopened: evidence grew from {row.weight:g} to {item['weight']:g}"
                for field in ("title", "rationale", "change", "targets", "evidence", "weight"):
                    setattr(row, field, item[field])
                row.updated_at = stamp
                reopened += 1
    return {"found": len(found), "created": created, "updated": updated, "reopened": reopened}


def proposals(tenant: str = "default", status: str | None = None) -> list[dict[str, Any]]:
    with session_scope() as s:
        q = select(FrameworkProposal).where(FrameworkProposal.tenant == tenant)
        if status:
            q = q.where(FrameworkProposal.status == status)
        rows = s.scalars(q.order_by(FrameworkProposal.status, FrameworkProposal.weight.desc()))
        return [_dict(p) for p in rows]


def decide(proposal_id: int, tenant: str, status: str, actor: str, note: str | None = None) -> dict[str, Any]:
    if status not in ("open", "accepted", "rejected", "done"):
        raise ValueError(f"Unknown status {status}")
    with session_scope() as s:
        row = s.get(FrameworkProposal, proposal_id)
        if row is None or row.tenant != tenant:
            raise KeyError(proposal_id)
        row.status, row.decided_by, row.note = status, actor, note
        row.updated_at = datetime.now(UTC)
        return _dict(row)


def raise_proposal(run_id: int, escalation: str) -> None:
    """A retro escalation becomes a framework proposal (deduplicated by its first words)."""
    import hashlib

    from .tenancy import run_tenant

    tenant = run_tenant(run_id) or "default"
    head = " ".join(escalation.split()[:4])
    signature = "retro:" + hashlib.sha256(head.encode()).hexdigest()[:16]
    stamp = datetime.now(UTC)
    with session_scope() as s:
        row = s.scalar(select(FrameworkProposal).where(FrameworkProposal.tenant == tenant,
                                                       FrameworkProposal.signature == signature))
        if row is None:
            s.add(FrameworkProposal(tenant=tenant, signature=signature, kind="retro", title=escalation[:300],
                                    rationale=f"Raised by the retro of run {run_id}: {escalation}",
                                    change="Decide: change the playbook or estimate, change the Org Profile, or "
                                           "accept and record a Decision in the ledger.",
                                    targets=[], evidence={"runs": [run_id]}, weight=1.0, created_at=stamp,
                                    updated_at=stamp))
        elif row.status == "open":
            runs = list((row.evidence or {}).get("runs", []))
            row.evidence = {**(row.evidence or {}), "runs": sorted(set(runs + [run_id]))}
            row.weight = float(len(row.evidence["runs"]))
            row.updated_at = stamp


def changes_markdown(tenant: str = "default") -> str:
    """Accepted proposals as a changelog entry + pull-request description."""
    accepted = proposals(tenant, "accepted")
    lines = [f"## Framework changes — {_today().isoformat()}", ""]
    if not accepted:
        return "\n".join(lines + ["No accepted proposals yet."]) + "\n"
    for p in accepted:
        lines += [f"### {p['title']}", "", f"- Kind: `{p['kind']}` · targets: "
                  + ", ".join(f"`{t}`" for t in p["targets"]), f"- Why: {p['rationale']}",
                  f"- Accepted by {p['decided_by']}" + (f": {p['note']}" if p["note"] else ""), "", "Change:", "",
                  *[f"    {line}" for line in p["change"].splitlines()], ""]
    lines += ["Checklist: bump each changed pack's `version` and `reviewed:`, add this entry to "
              "docs/framework-changelog.md, and run `python benchmarks/run.py --compare` (no regression)."]
    return "\n".join(lines) + "\n"


def health(tenant: str = "default") -> dict[str, Any]:
    with session_scope() as s:
        stats = gate_stats(s, tenant)
    return {"freshness": freshness(), "gates": stats, "proposals": proposals(tenant)}


def scan_all() -> None:
    """Worker entry point: every tenant (and 'default')."""
    from .models import Tenant

    with session_scope() as s:
        tenants = {"default", *s.scalars(select(Tenant.slug))}
    for tenant in sorted(tenants):
        try:
            result = scan(tenant)
            if result["created"] or result["reopened"]:
                log.info("framework proposals for %s: %s", tenant, result)
        except Exception:  # one tenant's data must not stop the others
            log.exception("evolution scan failed for %s", tenant)


# ---------------------------------------------------------------------------- tool pins (weekly workflow)


def _version_tuple(value: str) -> tuple[int, ...]:
    parts = []
    for piece in value.lstrip("vV").split("."):
        digits = "".join(ch for ch in piece if ch.isdigit())
        if not digits:
            break
        parts.append(int(digits))
    return tuple(parts)


def pinned_versions(dockerfile: str) -> dict[str, str]:
    """ARG NAME=version lines from the sandbox Dockerfile."""
    pins = {}
    for line in dockerfile.splitlines():
        line = line.strip()
        if line.startswith("ARG ") and "=" in line:
            name, _, value = line[4:].partition("=")
            pins[name.strip()] = value.strip().strip('"')
    return pins


def tool_updates(tools: list[dict[str, Any]], pins: dict[str, str], latest: dict[str, str]) -> list[dict[str, str]]:
    # known_bad: releases that were compromised or broken (e.g. Trivy 0.69.4-0.69.6, CVE-2026-33634)
    """Tools whose latest release (by repo) is newer than the Dockerfile pin."""
    out = []
    for tool in tools:
        arg, repo = tool.get("arg"), tool.get("repo")
        if not arg or not repo or arg not in pins or repo not in latest:
            continue
        newest = latest[repo].lstrip("vV")
        bad = {str(v).lstrip("vV") for v in tool.get("known_bad", [])}
        if pins[arg].lstrip("vV") in bad:  # the pin itself is a compromised release: most urgent
            out.append({"id": str(tool["id"]), "arg": str(arg), "pinned": pins[arg], "latest": newest,
                        "repo": str(repo), "warning": f"pinned {pins[arg]} is a known-bad release"})
        elif newest in bad:
            continue  # never propose a release listed as compromised; wait for the next one
        elif _version_tuple(newest) > _version_tuple(pins[arg]):
            out.append({"id": str(tool["id"]), "arg": str(arg), "pinned": pins[arg], "latest": newest,
                        "repo": str(repo)})
    return out


def health_report(today: date | None = None, updates: list[dict[str, str]] | None = None,
                  unchecked: list[str] | None = None) -> str:
    """Markdown for the weekly "Framework health" issue."""
    fresh = freshness(today)
    lines = [f"# Framework health — {fresh['today']}", "",
             "Opened by `.github/workflows/framework-health.yml` (docs/specs/evolution.md). Close it when every item "
             "below is done; it reopens next week if anything is still due.", "", "## Guardrail packs", ""]
    for p in fresh["packs"]:
        lines.append(f"- [{'x' if not p['overdue'] else ' '}] `{p['id']}` v{p['version']} — reviewed "
                     f"{p['reviewed'] or 'never'}, next review {p['due'] or 'now'}")
    std = fresh["standards"]
    lines += ["", "## Standards", "",
              f"- [{'x' if not std['overdue'] else ' '}] packs/standards.yaml checked {std['checked'] or 'never'} "
              f"(next {std['due'] or 'now'}). For each, open the source and confirm the edition:"]
    lines += [f"  - {s['name']}: {s['current']} — {s['source']}" for s in std["items"]]
    lines += ["", "## Analysis tools pinned in apps/sandbox/Dockerfile", ""]
    if updates is None:
        lines.append("- Not checked (no GitHub access).")
    else:
        lines += [f"- [ ] {'**URGENT** ' + u['warning'] + ' — ' if u.get('warning') else ''}{u['id']}: "
                  f"{u['pinned']} → {u['latest']} (set `ARG {u['arg']}={u['latest']}` after checking the release "
                  f"notes and checksums, https://github.com/{u['repo']}/releases)" for u in updates]
        lines += [f"- [ ] {repo}: latest release could not be looked up — check by hand" for repo in unchecked or []]
        if not updates and not unchecked:
            lines.append("- [x] Every pinned tool is on its latest release.")
    lines += ["", "## How to ship an update", "",
              "1. Change the pack / standards.yaml / Dockerfile pin in a branch; bump the pack `version` and `reviewed`.",
              "2. Add an entry to docs/framework-changelog.md.",
              "3. CI runs the tests, the security workflow and `benchmarks/run.py --compare`; merge only without regression."]
    return "\n".join(lines) + "\n"


def needs_attention(today: date | None = None, updates: list[dict[str, str]] | None = None,
                    unchecked: list[str] | None = None) -> bool:
    fresh = freshness(today)
    return bool(updates) or bool(unchecked) or fresh["standards"]["overdue"] or any(p["overdue"] for p in fresh["packs"])
