"""Governance: requirements baseline, change requests, the product ledger and lessons learnt (governance.md)."""

from __future__ import annotations

import hashlib
import json
import logging
import re
import threading
import time
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from sqlalchemy import select
from sqlalchemy.exc import IntegrityError

from .db import session_scope
from .models import LedgerEntry, Lesson, Node, Project, Run

log = logging.getLogger("specloom.governance")

GENESIS = "0" * 64
SPEC = "docs/spec"
GOV = "docs/governance"
BASELINE_FILE = f"{SPEC}/baseline.json"
DEFAULT_BASELINE = [
    f"{SPEC}/intake.md", f"{SPEC}/assumptions.md", f"{SPEC}/guardrails.md", f"{SPEC}/brd.md", f"{SPEC}/nfr.md",
    f"{SPEC}/prd.md", f"{SPEC}/ux.md", f"{SPEC}/architecture.md", f"{SPEC}/threat-model.md", f"{SPEC}/infra-plan.md",
]
PREFIX = {"change_request": "CR", "decision": "DEC", "lessons_applied": "LA", "ops": "OPS"}
CR_OPEN = {"proposed", "in_progress", "approved"}
INFRA_PLAYBOOKS = {"T07", "T11", "T17", "T18", "OP-rollback", "OP-destroy"}
_lock = threading.Lock()


def now() -> datetime:
    return datetime.now(UTC)


def _ts(value: datetime) -> str:
    return value.replace(tzinfo=None).isoformat(timespec="microseconds")


def product_key(path: str | Path) -> str:
    return str(Path(path).resolve())


# ============================================================================ baseline (§1)


def baseline_files(org: dict[str, Any] | None) -> list[str]:
    return list(((org or {}).get("governance") or {}).get("baseline_files") or DEFAULT_BASELINE)


def _sha(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def read_baseline(product_dir: Path) -> dict[str, Any] | None:
    path = product_dir / BASELINE_FILE
    if not path.is_file():
        return None
    try:
        return json.loads(path.read_text("utf-8"))
    except json.JSONDecodeError:
        return {"version": "?", "files": {}, "corrupt": True}


def write_baseline(product_dir: Path, version: str, files: list[str], cr: str | None = None,
                   changed: list[str] | None = None) -> dict[str, Any]:
    hashes = {f: _sha(product_dir / f) for f in files if (product_dir / f).is_file()}
    data = {"version": version, "created_at": now().isoformat(timespec="seconds"), "change_request": cr,
            "changed_by_cr": changed or [], "files": hashes}
    target = product_dir / BASELINE_FILE
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(json.dumps(data, indent=2) + "\n", encoding="utf-8")
    return data


def baseline_drift(product_dir: Path) -> list[str]:
    """Baselined files that differ from (or vanished since) the baseline. Empty when there is no baseline."""
    base = read_baseline(product_dir)
    if not base:
        return []
    drift = []
    for rel, digest in (base.get("files") or {}).items():
        path = product_dir / rel
        if not path.is_file() or _sha(path) != digest:
            drift.append(rel)
    return sorted(drift)


# ============================================================================ ledger (§3)


def _digest(prev: str, e: dict[str, Any]) -> str:
    body = json.dumps({"prev": prev, **e}, sort_keys=True, default=str)
    return hashlib.sha256(body.encode()).hexdigest()


def _hash_fields(row: LedgerEntry) -> dict[str, Any]:
    return {"seq": row.seq, "ref": row.ref, "kind": row.kind, "title": row.title, "status": row.status,
            "detail": row.detail or {}, "actor": row.actor, "run_id": row.run_id, "ts": _ts(row.created_at)}


def _tenant_of(s, key: str) -> str:
    from .tenancy import current

    project = s.scalar(select(Project).where(Project.workspace_path == key).order_by(Project.id))
    return project.tenant if project else current()


def _product_name(s, key: str) -> str:
    project = s.scalar(select(Project).where(Project.workspace_path == key).order_by(Project.id))
    return project.name if project else Path(key).name


def append(product_path: str | Path, kind: str, title: str, *, status: str | None = None,
           detail: dict[str, Any] | None = None, actor: str = "system", run_id: int | None = None,
           ref: str | None = None) -> str:
    """Append one entry to a product's ledger and return its ref. Safe across API and worker processes."""
    key = product_key(product_path)
    for attempt in range(5):
        try:
            with _lock, session_scope() as s:
                last = s.scalar(select(LedgerEntry).where(LedgerEntry.product_path == key)
                                .order_by(LedgerEntry.seq.desc()).limit(1))
                if ref is None:
                    prefix = PREFIX.get(kind, kind.upper()[:3])
                    refs = set(s.scalars(select(LedgerEntry.ref).where(LedgerEntry.product_path == key,
                                                                         LedgerEntry.kind == kind)))
                    ref = f"{prefix}-{len(refs) + 1:03d}"
                row = LedgerEntry(product_path=key, product_name=_product_name(s, key), tenant=_tenant_of(s, key),
                                  seq=(last.seq + 1) if last else 1,
                                  ref=ref, kind=kind, title=title[:300], status=status, detail=detail or {},
                                  actor=actor[:200], run_id=run_id, prev_hash=last.hash if last else GENESIS, hash="",
                                  created_at=now())
                s.add(row)
                s.flush()
                row.hash = _digest(row.prev_hash, _hash_fields(row))
                tenant, name = row.tenant, row.product_name
            _publish(kind, ref, title, status, detail or {}, tenant, name, key, run_id)
            return ref
        except IntegrityError:  # another process appended the same seq; retry on top of it
            time.sleep(0.05 * (attempt + 1))
    raise RuntimeError("Could not append to the ledger")


def _publish(kind: str, ref: str, title: str, status: str | None, detail: dict[str, Any], tenant: str, name: str,
             key: str, run_id: int | None) -> None:
    """Ledger entries that other tools care about go to the outbox (integrations.py)."""
    from . import integrations

    data = {"product": name or key, "product_path": key, "ref": ref, "title": title, "status": status,
            "run_id": run_id, "description": detail.get("description") or detail.get("summary") or ""}
    if kind == "change_request":
        first = status == "proposed" and not detail.get("note")
        integrations.emit("cr.raised" if first else "cr.status", data, tenant)
    elif kind in ("deviation", "release"):
        integrations.emit(kind, {**data, "detail": detail}, tenant)


def entries(product_path: str | Path) -> list[dict[str, Any]]:
    key = product_key(product_path)
    with session_scope() as s:
        rows = s.scalars(select(LedgerEntry).where(LedgerEntry.product_path == key).order_by(LedgerEntry.seq))
        return [{"seq": r.seq, "ref": r.ref, "kind": r.kind, "title": r.title, "status": r.status,
                 "detail": r.detail, "actor": r.actor, "run_id": r.run_id, "created_at": r.created_at.isoformat(),
                 "hash": r.hash} for r in rows]


def verify(product_path: str | Path) -> dict[str, Any]:
    key = product_key(product_path)
    with session_scope() as s:
        rows = list(s.scalars(select(LedgerEntry).where(LedgerEntry.product_path == key).order_by(LedgerEntry.seq)))
        prev = GENESIS
        for r in rows:
            if r.prev_hash != prev or r.hash != _digest(prev, _hash_fields(r)):
                return {"ok": False, "entries": len(rows), "broken_at": r.seq}
            prev = r.hash
        return {"ok": True, "entries": len(rows), "broken_at": None}


def products(tenant: str | None = None) -> list[dict[str, Any]]:
    with session_scope() as s:
        q = select(LedgerEntry)
        if tenant is not None:
            q = q.where(LedgerEntry.tenant == tenant)
        rows = list(s.scalars(q.order_by(LedgerEntry.product_path, LedgerEntry.seq)))
    out: dict[str, dict[str, Any]] = {}
    for r in rows:
        item = out.setdefault(r.product_path, {"product_path": r.product_path, "name": r.product_name,
                                               "folder": Path(r.product_path).name, "entries": 0, "tenant": r.tenant})
        item["entries"] += 1
        item["last_at"] = r.created_at.isoformat()
    for item in out.values():
        item["open_change_requests"] = sum(1 for cr in change_requests(item["product_path"]) if cr["status"] in CR_OPEN)
    return sorted(out.values(), key=lambda x: x.get("last_at", ""), reverse=True)


def change_requests(product_path: str | Path) -> list[dict[str, Any]]:
    """Current state of every CR: the first entry gives title and detail, the latest gives the status."""
    crs: dict[str, dict[str, Any]] = {}
    for e in entries(product_path):
        if e["kind"] != "change_request":
            continue
        cr = crs.setdefault(e["ref"], {"ref": e["ref"], "title": e["title"], "detail": e["detail"],
                                       "raised_by": e["actor"], "raised_at": e["created_at"], "history": []})
        cr["status"] = e["status"]
        cr["run_id"] = e["run_id"] or cr.get("run_id")
        cr["history"].append({"status": e["status"], "actor": e["actor"], "at": e["created_at"]})
    return list(crs.values())


def next_cr_ref(product_path: str | Path) -> str:
    return f"CR-{len(change_requests(product_path)) + 1:03d}"


def cr_status(product_path: str | Path, ref: str, status: str, actor: str = "system", run_id: int | None = None,
              note: str = "") -> None:
    current = next((c for c in change_requests(product_path) if c["ref"] == ref), None)
    if current is None or current["status"] == status:
        return
    append(product_path, "change_request", current["title"], status=status, ref=ref, actor=actor, run_id=run_id,
           detail={"note": note} if note else {})


def cloud_status(product_path: str | Path) -> dict[str, Any]:
    """Latest cloud decision recorded in the ledger (portability.md §1): deferred with candidates, or decided."""
    status: dict[str, Any] = {"deferred": False, "candidates": [], "cloud": None}
    for e in entries(product_path):
        detail = e["detail"] or {}
        if e["kind"] == "decision" and detail.get("cloud_decision") == "deferred":
            status = {"deferred": True, "candidates": detail.get("candidates", []), "cloud": None}
        elif e["kind"] == "decision" and detail.get("cloud_decision") == "decided":
            status = {"deferred": False, "candidates": [], "cloud": detail.get("cloud")}
    return status


def _run_info(run_id: int) -> dict[str, Any] | None:
    with session_scope() as s:
        run = s.get(Run, run_id)
        if run is None:
            return None
        project = s.get(Project, run.project_id)
        if project is None:
            return None
        intake = dict(project.intake or {})
        return {"product_path": project.workspace_path, "door": project.door, "kind": run.kind or "delivery",
                "tenant": project.tenant,
                "org_profile": project.org_profile, "stack": project.stack, "cloud": intake.get("deploy_target", "local"),
                "cr_ref": intake.get("cr_ref"), "name": project.name, "harness": run.harness}


def on_run_finished(run_id: int, status: str) -> None:
    """Ledger entries that only the end of a run can write. Never raises into the runner."""
    try:
        info = _run_info(run_id)
        if not info:
            return
        if info["kind"] == "ops":
            with session_scope() as s:
                agent = s.scalar(select(Node).where(Node.run_id == run_id, Node.handler == "agent"))
                title = agent.title if agent else "Operations run"
            append(info["product_path"], "ops", title, status=status, run_id=run_id)
        elif info["door"] == "change" and info["cr_ref"] and status in ("failed", "cancelled"):
            cr_status(info["product_path"], info["cr_ref"], status, run_id=run_id)
    except Exception:  # pragma: no cover - governance must never break delivery
        log.exception("ledger update failed for run %s", run_id)


# ============================================================================ lessons (§4)


def _normalise(text: str) -> str:
    first = next((ln.strip() for ln in text.splitlines() if ln.strip() and not ln.startswith("Loop ")), text.strip())
    first = re.sub(r"\b(?:US|F|CR|A|M|T|LL)-?\d+\b", "#", first, flags=re.I)
    first = re.sub(r"\d+", "#", first.lower())
    return re.sub(r"\s+", " ", first)[:160]


def _tokens(text: str) -> set[str]:
    return {w for w in re.findall(r"[a-z#]{3,}", _normalise(text))}


def similar(a: str, b: str, threshold: float = 0.7) -> bool:
    """Same problem, different wording (word-set overlap), e.g. two lists of missing tests for different stories."""
    ta, tb = _tokens(a), _tokens(b)
    if not ta or not tb:
        return False
    return len(ta & tb) / len(ta | tb) >= threshold


def _first_line(text: str) -> str:
    return next((ln.strip(" -#") for ln in text.splitlines() if ln.strip(" -#")), text.strip())[:160]


def _scope(playbooks: list[str], stack: str, cloud: str) -> dict[str, str]:
    if any(p in INFRA_PLAYBOOKS for p in playbooks):
        return {"cloud": cloud}
    if "build" in playbooks:
        return {"stack": stack}
    return {}


def _applied_refs(run_id: int) -> set[str]:
    with session_scope() as s:
        rows: list[dict[str, Any] | None] = list(s.scalars(select(Node.params).where(Node.run_id == run_id)))
        return {ref for params in rows for ref in (params or {}).get("lessons", [])}


def _org(org_id: str) -> dict[str, Any]:
    from . import packs

    try:
        return packs.get_org_profile(org_id)
    except packs.PackError:
        return {}


def raise_lesson(run_id: int, source: str, origin: str, origin_title: str, playbooks: list[str | None],
                 text: str) -> str | None:
    """Record a lesson (or count another occurrence). Returns its ref. Never raises into the runner."""
    try:
        info = _run_info(run_id)
        pbs = sorted({p for p in playbooks if p})
        if not info or not pbs or not text.strip():
            return None
        org = _org(info["org_profile"])
        signature = hashlib.sha1(  # identity, not security
            f"{info['org_profile']}|{source}|{origin}|{','.join(pbs)}|{_normalise(text)}".encode(),
            usedforsecurity=False).hexdigest()
        clean = text.strip()[:900]
        if source == "review":
            guidance = f"At “{origin_title}” a reviewer asked: “{clean}”. Build this in from the start."
        elif source == "gate":
            guidance = f"The check “{origin_title}” failed and sent work back. Make sure of this before you finish:\n{clean}"
        else:
            guidance = f"The first attempt at “{origin_title}” missed its own checks:\n{clean}"
        evidence = {"run_id": run_id, "product": info["name"], "at": now().isoformat(timespec="seconds"),
                    "text": clean[:400]}
        applied = _applied_refs(run_id)
        with _lock, session_scope() as s:
            lesson = s.scalar(select(Lesson).where(Lesson.org_profile == info["org_profile"],
                                                   Lesson.tenant == info["tenant"], Lesson.signature == signature))
            if lesson is None:  # not word-for-word the same: is it the same problem in other words?
                peers = s.scalars(select(Lesson).where(Lesson.org_profile == info["org_profile"],
                                                       Lesson.tenant == info["tenant"], Lesson.source == source,
                                                       Lesson.status != "retired").limit(300))
                lesson = next((p for p in peers if sorted(p.playbooks or []) == pbs and p.evidence
                               and similar(clean, str(p.evidence[0].get("text", "")))), None)
            if lesson is not None:
                lesson.occurrences += 1
                lesson.evidence = [*(lesson.evidence or []), evidence][-10:]
                if lesson.status == "active" and lesson.ref in applied:
                    lesson.recurrences += 1
                lesson.updated_at = now()
                return lesson.ref
            auto = bool((org.get("lessons") or {}).get("auto_activate"))
            lesson = Lesson(org_profile=info["org_profile"], tenant=info["tenant"], signature=signature, source=source,
                            title=f"{origin_title}: {_first_line(text)}"[:300], guidance=guidance, evidence=[evidence],
                            playbooks=pbs, scope=_scope(pbs, info["stack"], info["cloud"]),
                            status="active" if auto else "proposed", origin_product=info["product_path"],
                            origin_run_id=run_id)
            s.add(lesson)
            s.flush()
            lesson.ref = f"LL-{lesson.id:03d}"
            return lesson.ref
    except Exception:  # pragma: no cover - governance must never break delivery
        log.exception("could not record lesson for run %s", run_id)
        return None


def lesson_dict(lesson: Lesson) -> dict[str, Any]:
    return {"id": lesson.id, "ref": lesson.ref, "org_profile": lesson.org_profile, "source": lesson.source,
            "tenant": lesson.tenant, "title": lesson.title, "guidance": lesson.guidance, "evidence": lesson.evidence,
            "playbooks": lesson.playbooks, "scope": lesson.scope, "status": lesson.status,
            "occurrences": lesson.occurrences, "times_applied": lesson.times_applied,
            "recurrences": lesson.recurrences, "origin_product": Path(lesson.origin_product).name,
            "decided_by": lesson.decided_by, "created_at": lesson.created_at.isoformat(),
            "updated_at": lesson.updated_at.isoformat()}


def list_lessons(org_profile: str | None = None, status: str | None = None,
                 tenant: str | None = None) -> list[dict[str, Any]]:
    with session_scope() as s:
        q = select(Lesson)
        if tenant is not None:
            q = q.where(Lesson.tenant == tenant)
        if org_profile:
            q = q.where(Lesson.org_profile == org_profile)
        if status:
            q = q.where(Lesson.status == status)
        rows = s.scalars(q.order_by(Lesson.occurrences.desc(), Lesson.id))
        return [lesson_dict(r) for r in rows]


def lessons_for(org_profile: str, stack: str, cloud: str, tenant: str = "default") -> list[dict[str, Any]]:
    """Active lessons that fit this project: universal ones, plus those for its stack or cloud. Never another
    tenant's lessons."""
    out = []
    for lesson in list_lessons(org_profile, "active", tenant):
        scope = lesson["scope"] or {}
        if scope.get("cloud") and scope["cloud"] != cloud:
            continue
        if scope.get("stack") and scope["stack"] != stack:
            continue
        out.append(lesson)
    return out


def mark_applied(refs: set[str]) -> None:
    if not refs:
        return
    with session_scope() as s:
        for lesson in s.scalars(select(Lesson).where(Lesson.ref.in_(sorted(refs)))):
            lesson.times_applied += 1


def update_lesson(lesson_id: int, actor: str, status: str | None = None, title: str | None = None,
                  guidance: str | None = None, playbooks: list[str] | None = None) -> dict[str, Any]:
    with session_scope() as s:
        lesson = s.get(Lesson, lesson_id)
        if lesson is None:
            raise KeyError(lesson_id)
        if status:
            if status not in ("proposed", "active", "retired"):
                raise ValueError("status must be proposed, active or retired")
            lesson.status = status
            lesson.decided_by = actor
        if title:
            lesson.title = title[:300]
        if guidance:
            lesson.guidance = guidance[:4000]
        if playbooks is not None:
            lesson.playbooks = sorted({p for p in playbooks if p})
        lesson.updated_at = now()
        return lesson_dict(lesson)


def create_manual(org_profile: str, title: str, guidance: str, playbooks: list[str], actor: str,
                  scope: dict[str, str] | None = None, tenant: str = "default") -> dict[str, Any]:
    signature = hashlib.sha1(f"manual|{org_profile}|{title}|{now().isoformat()}".encode(),
                             usedforsecurity=False).hexdigest()
    with session_scope() as s:
        lesson = Lesson(org_profile=org_profile, tenant=tenant, signature=signature, source="manual", title=title[:300],
                        guidance=guidance[:4000], playbooks=sorted(set(playbooks)), scope=scope or {},
                        status="active", decided_by=actor, evidence=[{"by": actor, "at": now().isoformat()}])
        s.add(lesson)
        s.flush()
        lesson.ref = f"LL-{lesson.id:03d}"
        return lesson_dict(lesson)


def export_markdown(org_profile: str | None = None, tenant: str | None = None) -> str:
    lines = ["# Lessons learnt library", "",
             "Active lessons are added to every matching task of every new project. Proposed lessons wait for an "
             "architect. Retired lessons are kept for history.", ""]
    for status in ("active", "proposed", "retired"):
        items = list_lessons(org_profile, status, tenant)
        lines += [f"## {status.capitalize()} ({len(items)})", ""]
        for x in items:
            scope = ", ".join(f"{k}={v}" for k, v in (x["scope"] or {}).items()) or "all projects"
            lines += [f"### {x['ref']} — {x['title']}",
                      f"Playbooks: {', '.join(x['playbooks'])} · Scope: {scope} · Source: {x['source']} · "
                      f"Seen {x['occurrences']}× · Applied {x['times_applied']}× · Recurred {x['recurrences']}×", "",
                      x["guidance"], ""]
    return "\n".join(lines) + "\n"


# ============================================================================ export into the product


def render_ledger_md(product_path: str | Path) -> str:
    rows = entries(product_path)
    check = verify(product_path)
    lines = ["# Ledger", "",
             "Append-only record of every baseline, change request, decision, release and operation for this "
             f"product, written by SpecLoom. Chain check: {'intact' if check['ok'] else 'BROKEN'} "
             f"({check['entries']} entries).", "", "## Change requests", "",
             "| CR | Title | Status | Raised by |", "|---|---|---|---|"]
    for cr in change_requests(product_path):
        lines.append(f"| {cr['ref']} | {cr['title']} | {cr['status']} | {cr['raised_by']} |")
    lines += ["", "## All entries", "", "| # | Ref | Kind | Title | Status | By | When |", "|---|---|---|---|---|---|---|"]
    for e in rows:
        title = e["title"].replace("|", "/")
        lines.append(f"| {e['seq']} | {e['ref']} | {e['kind']} | {title} | {e['status'] or ''} | {e['actor']} | "
                     f"{e['created_at'][:19]} |")
    return "\n".join(lines) + "\n"


def render_lessons_md(product_path: str | Path, applied: set[str]) -> str:
    key = product_key(product_path)
    with session_scope() as s:
        raised = [lesson_dict(x) for x in s.scalars(select(Lesson).where(Lesson.origin_product == key))]
        used = [lesson_dict(x) for x in s.scalars(select(Lesson).where(Lesson.ref.in_(sorted(applied))))] if applied else []
    lines = ["# Lessons learnt", "", "## Raised while building this product", ""]
    lines += [f"- **{x['ref']}** ({x['status']}, seen {x['occurrences']}×) {x['title']}" for x in raised] or ["- None."]
    lines += ["", "## Lessons from earlier projects applied here", ""]
    lines += [f"- **{x['ref']}** {x['title']}" for x in used] or ["- None."]
    return "\n".join(lines) + "\n"


def export_to_product(product_dir: Path, run_id: int | None) -> list[str]:
    applied = _applied_refs(run_id) if run_id else set()
    (product_dir / GOV).mkdir(parents=True, exist_ok=True)
    (product_dir / GOV / "ledger.md").write_text(render_ledger_md(product_dir), encoding="utf-8")
    (product_dir / GOV / "ledger.json").write_text(json.dumps(entries(product_dir), indent=2, default=str) + "\n",
                                                   encoding="utf-8")
    (product_dir / GOV / "lessons-learnt.md").write_text(render_lessons_md(product_dir, applied), encoding="utf-8")
    return [f"{GOV}/ledger.md", f"{GOV}/ledger.json", f"{GOV}/lessons-learnt.md"]


def lesson_tenant(lesson_id: int) -> str | None:
    with session_scope() as s:
        lesson = s.get(Lesson, lesson_id)
        return lesson.tenant if lesson else None
