"""Best practices as an enforced layer (docs/specs/practices.md).

A practice pack (packs/practices/<topic>/) holds steering the agents follow, rules that are checked, a review
checklist, the standards (and versions) it follows, and which tasks / layers / languages it applies to.
Every rule has a check; a practice that nothing checks is rejected when the pack loads. The g.practices gate runs
the checks and writes a conformance score (docs/quality/practices.md) that the portal and the sign-off pack show.
"""

from __future__ import annotations

import fnmatch
import json
import re
from collections.abc import Awaitable, Callable
from dataclasses import dataclass, field
from functools import lru_cache
from pathlib import Path
from typing import Any

import yaml

from .packs import PackError, _packs_dir

SEVERITIES = {"required": 3, "recommended": 1}
# kind -> fields the check needs
CHECK_KINDS: dict[str, tuple[str, ...]] = {
    "exists": ("paths",),           # at least one file matches one of the globs
    "contains": ("paths", "pattern"),  # some matching file contains the regex
    "absent": ("paths", "pattern"),    # no matching file contains the regex
    "command": ("run",),            # runs in the sandbox; exit code 0 passes
    "gate": ("gate",),              # passes when that gate passed in this run (ZAP, k6, contract tests, ...)
}
GATES = {"g.practices", "g.security", "g.tests", "g.perf", "g.dast", "g.contract", "g.infra_policy", "g.trace",
         "g.infra_verify", "g.live", "g.test_integrity", "g.visual", "g.reference",
         "g.eol", "g.review", "g.regression"}
SKIP_DIRS = {".git", "node_modules", "vendor", ".venv", "venv", "dist", "build", ".next", "target", "Pods",
             ".dart_tool", ".gradle", "__pycache__"}
MAX_FILE = 1_000_000
REPORT_MD = "docs/quality/practices.md"
REPORT_JSON = "docs/quality/practices.json"
SCOPE_KEYS = ("tasks", "layers", "languages", "deploy", "options", "stacks")


@dataclass
class Scope:
    """What a product (or one task of it) is: used to decide which packs and rules apply."""

    layers: set[str] = field(default_factory=set)
    languages: set[str] = field(default_factory=set)
    deploy: str = "local"
    options: set[str] = field(default_factory=set)
    stack: str = ""
    task: str | None = None  # playbook id: T12, build, ...

    def matches(self, cond: dict[str, Any] | None, *, for_task: bool = False) -> bool:
        cond = cond or {}
        checks = {"layers": self.layers, "languages": self.languages, "options": self.options,
                  "deploy": {self.deploy}, "stacks": {self.stack}}
        for key, have in checks.items():
            want = cond.get(key)
            if want and not (set(want) & have):
                return False
        if for_task and cond.get("tasks") and self.task not in cond["tasks"]:
            return False
        return True


# ---------------------------------------------------------------------------- loading + validation


def _known_standards() -> set[str]:
    path = _packs_dir() / "standards.yaml"
    data = yaml.safe_load(path.read_text("utf-8")) if path.is_file() else {}
    return {s["id"] for s in (data or {}).get("standards", [])}


def validate_pack(pack: dict[str, Any], folder: Path, standards: set[str] | None = None) -> list[str]:
    """Problems that stop a practice pack from loading. A rule without a check is never accepted."""
    standards = standards if standards is not None else _known_standards()
    pid = pack.get("id") or folder.name
    problems = [f"{pid}: missing '{k}'" for k in ("id", "name", "version", "standards", "applies_to", "rules")
                if not pack.get(k)]
    for k in ("steering", "checklist"):
        name = pack.get(k) or f"{k}.md"
        if not (folder / name).is_file():
            problems.append(f"{pid}: {k} file {name} not found")
    for std in pack.get("standards") or []:
        if not isinstance(std, dict) or not std.get("id") or not std.get("version"):
            problems.append(f"{pid}: each standard needs an id and the version followed")
        elif std["id"] not in standards:
            problems.append(f"{pid}: standard '{std['id']}' is not in packs/standards.yaml")
    unknown = set(pack.get("applies_to") or {}) - set(SCOPE_KEYS)
    if unknown:
        problems.append(f"{pid}: unknown applies_to keys {sorted(unknown)}")
    seen: set[str] = set()
    for rule in pack.get("rules") or []:
        rid = rule.get("id", "?")
        if rid in seen:
            problems.append(f"{pid}: duplicate rule {rid}")
        seen.add(rid)
        if not rule.get("title"):
            problems.append(f"{pid}/{rid}: missing title")
        if rule.get("severity", "required") not in SEVERITIES:
            problems.append(f"{pid}/{rid}: severity must be required or recommended")
        if rule.get("gate", "g.practices") not in GATES:
            problems.append(f"{pid}/{rid}: gate '{rule.get('gate')}' is not a SpecLoom gate")
        check = rule.get("check")
        if not isinstance(check, dict) or check.get("kind") not in CHECK_KINDS:
            problems.append(f"{pid}/{rid}: has no check — a practice that nothing checks doesn't count "
                            f"(kinds: {', '.join(CHECK_KINDS)})")
            continue
        missing = [f for f in CHECK_KINDS[check["kind"]] if not check.get(f)]
        if missing:
            problems.append(f"{pid}/{rid}: {check['kind']} check needs {', '.join(missing)}")
        if check.get("pattern"):
            try:
                re.compile(check["pattern"])
            except re.error as exc:
                problems.append(f"{pid}/{rid}: bad pattern ({exc})")
        if rule.get("when") and set(rule["when"]) - set(SCOPE_KEYS):
            problems.append(f"{pid}/{rid}: unknown when keys")
    return problems


@lru_cache(maxsize=4)
def _load_all(root: str) -> tuple[dict[str, Any], ...]:
    base = Path(root) / "practices"
    if not base.is_dir():
        return ()
    standards = _known_standards()
    packs, problems, rule_ids = [], [], set[str]()
    for folder in sorted(p for p in base.iterdir() if p.is_dir()):
        file = folder / "pack.yaml"
        if not file.is_file():
            continue
        pack = yaml.safe_load(file.read_text("utf-8")) or {}
        found = validate_pack(pack, folder, standards)
        for rule in pack.get("rules") or []:
            if rule.get("id") in rule_ids:
                found.append(f"{pack.get('id')}/{rule['id']}: rule id already used by another pack")
            rule_ids.add(rule.get("id"))
        problems += found
        pack["_dir"] = str(folder)
        pack["_steering"] = (folder / (pack.get("steering") or "steering.md")).read_text("utf-8") \
            if (folder / (pack.get("steering") or "steering.md")).is_file() else ""
        pack["_checklist"] = (folder / (pack.get("checklist") or "checklist.md")).read_text("utf-8") \
            if (folder / (pack.get("checklist") or "checklist.md")).is_file() else ""
        packs.append(pack)
    if problems:
        raise PackError("Practice packs are invalid:\n" + "\n".join(f"- {p}" for p in problems))
    return tuple(packs)


def load() -> list[dict[str, Any]]:
    return list(_load_all(str(_packs_dir())))


def get(pack_id: str) -> dict[str, Any]:
    for pack in load():
        if pack["id"] == pack_id:
            return pack
    raise PackError(f"Unknown practice pack: {pack_id}")


def summary() -> list[dict[str, Any]]:
    return [{"id": p["id"], "name": p["name"], "version": p["version"], "standards": p["standards"],
             "applies_to": p["applies_to"], "rules": len(p["rules"]),
             "required": sum(r.get("severity", "required") == "required" for r in p["rules"])} for p in load()]


# ---------------------------------------------------------------------------- scope of a product


RTL = ("ar", "he", "fa", "ur")


def scope_for(intake: Any, stack: dict[str, Any], lanes: list[str], task: str | None = None,
              org: dict[str, Any] | None = None) -> Scope:
    from . import stackspec

    get_ = intake.get if isinstance(intake, dict) else (lambda k, d=None: getattr(intake, k, d))
    langs = {t.get("language") for t in stackspec.resolve(stack).values() if t.get("language")}
    platforms = set(get_("platforms", []) or [])
    layers = set(lanes) | ({"mobile"} if platforms & {"ios", "android", "mobile"} else set())
    if platforms & {"web"}:
        layers.add("web")
    if platforms & {"api"}:
        layers.add("backend")
    options = set(get_("practice_options", []) or [])
    if get_("reference_urls", None):
        options.add("reference")
    locales = ((org or {}).get("standards") or {}).get("locales") or []
    if any(str(x).split("-")[0] in RTL for x in locales):
        options.add("rtl")
    return Scope(layers=layers, languages={str(x) for x in langs}, deploy=get_("deploy_target", "local") or "local",
                 options=options, stack=stack.get("id", ""), task=task)


def applicable(scope: Scope, org: dict[str, Any] | None = None) -> list[dict[str, Any]]:
    excluded = set(((org or {}).get("practices") or {}).get("exclude") or {})
    return [p for p in load() if p["id"] not in excluded and scope.matches(p.get("applies_to"))]


def steering_for(scope: Scope, org: dict[str, Any] | None = None, limit: int = 7000) -> str:
    """The practice steering for one task: only packs whose applies_to.tasks includes it (or that list none)."""
    parts = []
    for pack in applicable(scope, org):
        if scope.task and not scope.matches(pack.get("applies_to"), for_task=True):
            continue
        stds = ", ".join(f"{s['id']} {s['version']}" for s in pack["standards"])
        parts.append(f"## {pack['name']} (v{pack['version']}; follows {stds})\n{pack['_steering'].strip()}")
    text = "\n\n".join(parts)
    if len(text) > limit:
        text = text[:limit].rsplit("\n", 1)[0] + "\n(… the full guides are in packs/practices/; the gate checks them)"
    return text


# ---------------------------------------------------------------------------- evaluation


def _files(root: Path, globs: list[str]) -> list[Path]:
    out = []
    for path in root.rglob("*"):
        rel = path.relative_to(root)
        if any(part in SKIP_DIRS for part in rel.parts) or not path.is_file():
            continue
        r = rel.as_posix()
        if any(fnmatch.fnmatch(r, g) or fnmatch.fnmatch(path.name, g) for g in globs):
            out.append(path)
    return out


def _grep(files: list[Path], pattern: str) -> list[str]:
    rx = re.compile(pattern, re.MULTILINE)
    hits = []
    for f in files:
        if f.stat().st_size > MAX_FILE:
            continue
        text = f.read_text("utf-8", errors="ignore")
        m = rx.search(text)
        if m:
            hits.append(f"{f.as_posix()}:{text[:m.start()].count(chr(10)) + 1}")
    return hits


Runner = Callable[[str], Awaitable[tuple[int, str]]]


async def evaluate(product: Path, scope: Scope, org: dict[str, Any] | None = None,
                   run: Runner | None = None, gate_results: dict[str, str] | None = None,
                   values: dict[str, Any] | None = None) -> dict[str, Any]:
    """Check every applicable rule. `run` executes command checks (sandbox); without it they are 'not_run'."""
    excluded = ((org or {}).get("practices") or {}).get("exclude") or {}
    values = {"coverage_min": ((org or {}).get("standards") or {}).get("test_coverage_min", 80), **(values or {})}
    results = []
    for pack in applicable(scope, org):
        for rule in pack["rules"]:
            if not scope.matches(rule.get("when")):
                continue
            row = {"pack": pack["id"], "rule": rule["id"], "title": rule["title"],
                   "severity": rule.get("severity", "required"), "gate": rule.get("gate", "g.practices"),
                   "standard": rule.get("standard", "")}
            if rule["id"] in excluded:
                results.append({**row, "status": "excluded", "detail": str(excluded[rule["id"]])})
                continue
            check = rule["check"]
            kind = check["kind"]
            paths = [str(p).format(**values) for p in (check.get("paths") or [])]
            try:
                if kind == "exists":
                    hit = _files(product, paths)
                    status, detail = ("passed", hit[0].relative_to(product).as_posix()) if hit else \
                        ("failed", f"none of {', '.join(paths)} found")
                elif kind == "contains":
                    hits = _grep(_files(product, paths), check["pattern"])
                    status, detail = ("passed", hits[0].replace(str(product) + "/", "")) if hits else \
                        ("failed", f"no {', '.join(paths)} contains /{check['pattern']}/")
                elif kind == "absent":
                    hits = _grep(_files(product, paths), check["pattern"])
                    status, detail = ("failed", "found at " + ", ".join(h.replace(str(product) + "/", "")
                                                                        for h in hits[:5])) if hits else \
                        ("passed", "not found")
                elif kind == "gate":
                    got = _gate_status(gate_results or {}, check["gate"])
                    status = {"passed": "passed", "failed": "failed"}.get(got or "", "not_run")
                    detail = f"{check['gate']}: {got or 'not part of this run'}"
                else:  # command
                    if run is None:
                        status, detail = "not_run", "commands run only in the sandbox"
                    else:
                        code, out = await run(str(check["run"]).format(**values))
                        status = "passed" if code == 0 else "failed"
                        detail = "\n".join(out.strip().splitlines()[-6:])[-600:] or f"exit {code}"
            except (OSError, KeyError, re.error) as exc:
                status, detail = "failed", f"check could not run: {exc}"
            if status == "failed" and rule.get("fix"):
                detail += f" — fix: {rule['fix']}"
            results.append({**row, "status": status, "detail": detail})
    return score(results)


def _gate_status(results: dict[str, str], gate: str) -> str | None:
    """g.dast passes when every g.dast.<environment> node passed; failed if any failed."""
    found = [v for k, v in results.items() if k == gate or k.startswith(gate + ".")]
    if not found:
        return None
    if any(v == "failed" for v in found):
        return "failed"
    return "passed" if all(v == "passed" for v in found) else found[0]


def score(results: list[dict[str, Any]]) -> dict[str, Any]:
    def pct(rows: list[dict[str, Any]]) -> float | None:
        counted = [r for r in rows if r["status"] in ("passed", "failed")]
        total = sum(SEVERITIES[r["severity"]] for r in counted)
        return round(100 * sum(SEVERITIES[r["severity"]] for r in counted if r["status"] == "passed") / total, 1) \
            if total else None

    by_pack = {}
    for pid in dict.fromkeys(r["pack"] for r in results):
        by_pack[pid] = pct([r for r in results if r["pack"] == pid])
    return {
        "score": pct(results),
        "by_pack": by_pack,
        "required_failed": [r for r in results if r["status"] == "failed" and r["severity"] == "required"],
        "counts": {s: sum(r["status"] == s for r in results) for s in ("passed", "failed", "not_run", "excluded")},
        "results": results,
    }


def report_markdown(report: dict[str, Any]) -> str:
    lines = ["# Practice conformance", "",
             f"**Score: {report['score'] if report['score'] is not None else 'n/a'} / 100** — "
             + ", ".join(f"{v} {k.replace('_', ' ')}" for k, v in report["counts"].items()), "",
             "Required rules weigh 3, recommended 1. Rules not run (commands outside the sandbox, gates not in this "
             "run) are not counted; excluded rules list the reason the organisation gave.", "",
             "| Pack | Score |", "|---|---|"]
    lines += [f"| {p} | {s if s is not None else 'n/a'} |" for p, s in report["by_pack"].items()]
    lines += ["", "| Rule | Severity | Result | Detail |", "|---|---|---|---|"]
    icon = {"passed": "✅", "failed": "❌", "not_run": "⏸", "excluded": "➖"}
    for r in report["results"]:
        detail = r["detail"].replace("|", "\\|").replace("\n", " ")[:220]
        lines.append(f"| {r['rule']} {r['title']} | {r['severity']} | {icon[r['status']]} {r['status']} | {detail} |")
    return "\n".join(lines) + "\n"


def write_report(product: Path, report: dict[str, Any]) -> None:
    (product / REPORT_MD).parent.mkdir(parents=True, exist_ok=True)
    (product / REPORT_MD).write_text(report_markdown(report), encoding="utf-8")
    (product / REPORT_JSON).write_text(json.dumps(report, indent=2), encoding="utf-8")


def read_report(product: Path) -> dict[str, Any] | None:
    path = product / REPORT_JSON
    return json.loads(path.read_text("utf-8")) if path.is_file() else None
