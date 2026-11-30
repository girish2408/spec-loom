"""Stack packs must declare a full toolchain to be "supported" (docs/specs/practices.md §3).

A stack names a language per code layer (toolchain.<layer>.language). The language pack (packs/languages/) supplies
formatter, linter, type checker, unit tests, coverage, SAST, dependency audit, layout and naming; the stack adds
integration and end-to-end tests, build and container recipe, and may override anything. Support tiers:
certified (a golden project passes the conformance gate weekly), community, experimental.
"""

from __future__ import annotations

from functools import lru_cache
from pathlib import Path
from typing import Any

import yaml

from .packs import PackError, _packs_dir

REQUIRED = ("formatter", "linter", "type_checker", "unit", "integration", "e2e", "coverage", "sast",
            "dependency_audit", "layout", "build", "container")
NA_ALLOWED = {"type_checker", "integration", "e2e", "container", "coverage", "dependency_audit"}  # "n/a: reason"
LANGUAGE_REQUIRED = ("formatter", "linter", "type_checker", "unit", "coverage", "sast", "dependency_audit", "layout",
                     "naming", "commands", "runtime")
TIERS = ("certified", "community", "experimental")
NON_CODE = {"data", "infra", "docs"}
CERTIFIED_MIN_SCORE = 85


@lru_cache(maxsize=4)
def _languages(root: str) -> dict[str, dict[str, Any]]:
    base = Path(root) / "languages"
    out: dict[str, dict[str, Any]] = {}
    for f in sorted(base.glob("*.yaml")) if base.is_dir() else []:
        lang = yaml.safe_load(f.read_text("utf-8")) or {}
        for key in [lang.get("id"), *(lang.get("aliases") or [])]:
            if key:
                out[str(key)] = lang
    return out


def languages() -> dict[str, dict[str, Any]]:
    return _languages(str(_packs_dir()))


def language(lang_id: str) -> dict[str, Any]:
    lang = languages().get(lang_id)
    if lang is None:
        raise PackError(f"Unknown language pack: {lang_id}")
    return lang


def validate_language(lang: dict[str, Any]) -> list[str]:
    lid = lang.get("id", "?")
    problems = [f"language {lid}: missing {k}" for k in LANGUAGE_REQUIRED if not lang.get(k)]
    for cmd in ("format_check", "lint", "typecheck", "test", "audit"):
        if not (lang.get("commands") or {}).get(cmd):
            problems.append(f"language {lid}: commands.{cmd} missing")
    if not (lang.get("runtime") or {}).get("eol"):
        problems.append(f"language {lid}: runtime.eol (endoflife.date product) missing")
    return problems


def resolve(stack: dict[str, Any]) -> dict[str, dict[str, Any]]:
    """Per code layer: the language pack's toolchain with the stack's overrides on top."""
    out: dict[str, dict[str, Any]] = {}
    for layer, spec in (stack.get("toolchain") or {}).items():
        spec = dict(spec or {})
        lang = languages().get(str(spec.get("language", "")), {})
        merged = {k: v for k, v in lang.items() if k in (*REQUIRED, "naming", "commands", "runtime", "idioms")}
        merged.update(spec)
        if lang:
            merged["commands"] = {**(lang.get("commands") or {}), **(spec.get("commands") or {})}
        out[layer] = merged
    return out


def validate(stack: dict[str, Any], root: Path | None = None) -> list[str]:
    """Why a stack is not 'supported' (empty list = supported)."""
    sid = stack.get("id", "?")
    problems = []
    tier = stack.get("tier", "experimental")
    if tier not in TIERS:
        problems.append(f"{sid}: tier must be one of {', '.join(TIERS)}")
    toolchain = stack.get("toolchain") or {}
    if not toolchain:
        return [*problems, f"{sid}: no toolchain declared (formatter, linter, type checker, tests, coverage, SAST, "
                           "dependency audit, layout, build and container for each code layer)"]
    for layer, spec in resolve(stack).items():
        if layer in NON_CODE:
            continue
        lang_id = (toolchain.get(layer) or {}).get("language")
        if not lang_id:
            problems.append(f"{sid}/{layer}: no language")
        elif lang_id not in languages():
            problems.append(f"{sid}/{layer}: language pack '{lang_id}' not found")
        for key in REQUIRED:
            value = spec.get(key)
            if not value:
                problems.append(f"{sid}/{layer}: {key} not declared")
            elif isinstance(value, str) and "TODO" in value:
                problems.append(f"{sid}/{layer}: {key} is still a TODO")
            elif isinstance(value, str) and value.lower().startswith("n/a") and key not in NA_ALLOWED:
                problems.append(f"{sid}/{layer}: {key} cannot be n/a")
            elif isinstance(value, str) and value.lower().startswith("n/a") and len(value) < 8:
                problems.append(f"{sid}/{layer}: {key} is n/a without a reason")
    for lane, cfg in (stack.get("lanes") or {}).items():
        if lane not in NON_CODE and lane != "docs" and isinstance(cfg, dict) and not cfg.get("test") \
                and lane not in ("ios", "android"):
            problems.append(f"{sid}: lane {lane} has no test command")
    if tier == "certified":
        # The golden projects live in the SpecLoom repository (CI proves them weekly); an installed package does not
        # ship them, so the check only applies where the benchmarks folder exists.
        bench = (root or _packs_dir().parent) / "benchmarks" / "golden-projects"
        if bench.is_dir() and not (bench / sid / "golden.yaml").is_file():
            problems.append(f"{sid}: certified needs a golden project at benchmarks/golden-projects/{sid}/golden.yaml")
    return problems


def support(stack: dict[str, Any], root: Path | None = None) -> dict[str, Any]:
    problems = validate(stack, root)
    return {"supported": not problems, "tier": stack.get("tier", "experimental"), "problems": problems}


def matrix(stacks: list[dict[str, Any]], root: Path | None = None) -> list[dict[str, Any]]:
    rows = []
    for s in stacks:
        res = resolve(s)
        rows.append({"id": s["id"], "name": s.get("name", s["id"]), "kind": s.get("kind", "fullstack"),
                     **support(s, root),
                     "layers": {layer: f"{t.get('framework') or t.get('language')}" for layer, t in res.items()},
                     "languages": sorted({str(t.get("language")) for t in res.values() if t.get("language")})})
    order = {t: i for i, t in enumerate(TIERS)}
    return sorted(rows, key=lambda r: (order.get(r["tier"], 9), not r["supported"], r["id"]))


def matrix_markdown(rows: list[dict[str, Any]]) -> str:
    lines = ["# Supported stacks", "",
             "Generated from `packs/stacks/` by `scripts/gen_support_matrix.py` — do not edit by hand.", "",
             "- **Certified**: a golden project for the stack passes the conformance gate in CI every week; "
             "scores are published by the *Conformance* workflow.",
             "- **Community**: the stack pack declares the full toolchain and validates, but has no golden project.",
             "- **Experimental**: drafts (for example from `specloom stack draft`) or packs still missing parts.", "",
             "| Stack | Tier | Supported | Kind | Layers |", "|---|---|---|---|---|"]
    for r in rows:
        layers = "; ".join(f"{k}: {v}" for k, v in r["layers"].items())
        ok = "✅" if r["supported"] else "❌ " + "; ".join(r["problems"][:2])
        lines.append(f"| `{r['id']}` {r['name']} | {r['tier']} | {ok} | {r['kind']} | {layers} |")
    return "\n".join(lines) + "\n"


# ---------------------------------------------------------------------------- bring your own stack

KEYWORDS = {  # description word -> language pack
    "python": "python", "django": "python", "fastapi": "python", "flask": "python",
    "typescript": "typescript", "javascript": "typescript", "node": "typescript", "react": "typescript",
    "angular": "typescript", "vue": "typescript", "nuxt": "typescript", "nestjs": "typescript", "next": "typescript",
    "java": "java", "spring": "java", "kotlin": "kotlin", "ktor": "kotlin", "compose": "kotlin",
    "c#": "csharp", ".net": "csharp", "dotnet": "csharp", "maui": "csharp", "blazor": "csharp",
    "go": "go", "golang": "go", "gin": "go", "chi": "go", "swift": "swift", "swiftui": "swift",
    "flutter": "dart", "dart": "dart", "rust": "rust", "axum": "rust", "php": "php", "laravel": "php",
    "ruby": "ruby", "rails": "ruby", "sql": "sql", "postgres": "sql",
}
WEB_WORDS = ("react", "angular", "vue", "nuxt", "next", "svelte", "blazor", "razor", "thymeleaf", "web")
MOBILE_WORDS = ("ios", "android", "swiftui", "compose", "flutter", "maui", "react native", "mobile", "expo")


def draft(description: str = "", repo: Path | None = None, stack_id: str = "custom") -> dict[str, Any]:
    """A draft stack pack (tier: experimental) from a description and/or an existing repo, plus its problems."""
    from . import repos

    text = description.lower()
    found_langs: list[str] = []
    for word, lang in KEYWORDS.items():
        if (len(word) <= 3 and f" {word} " in f" {text} ") or (len(word) > 3 and word in text):
            if lang not in found_langs:
                found_langs.append(lang)
    lanes: dict[str, Any] = {}
    if repo is not None and repo.is_dir():
        conv = repos.conventions(repo)
        lanes = dict(conv.get("lanes") or {})
        packs_by_id: dict[str, dict[str, Any]] = {str(lg["id"]): lg for lg in languages().values()}
        for lid, spec in packs_by_id.items():
            pats = [str(p) for p in spec.get("files") or [] if not str(p).endswith("/")]
            if lid not in found_langs and any(
                    next(iter(repo.glob(prefix + pat)), None) for pat in pats for prefix in ("", "*/", "*/*/")):
                found_langs.append(lid)
    found_langs = [lang for lang in found_langs if lang != "sql"] or ["typescript"]
    backend_lang = next((x for x in found_langs if x not in ("swift", "dart")), found_langs[0])
    toolchain: dict[str, Any] = {"backend": _layer(backend_lang, "TODO: integration tests (Testcontainers)")}
    if any(w in text for w in WEB_WORDS) and "typescript" in found_langs:
        toolchain["web"] = _layer("typescript", "TODO: component tests", e2e="Playwright")
    if any(w in text for w in MOBILE_WORDS):
        mob = next((x for x in found_langs if x in ("swift", "dart", "kotlin", "csharp")), "typescript")
        toolchain["mobile"] = _layer(mob, "TODO: integration tests", e2e="Maestro",
                                     container="n/a: mobile apps ship through the app stores")
    if not lanes:
        lanes = {layer: {"owns": [f"{'services/api' if layer == 'backend' else 'apps/' + layer}/**"],
                         "lint": language(t["language"])["commands"]["lint"],
                         "test": language(t["language"])["commands"]["test"]} for layer, t in toolchain.items()}
    lanes.setdefault("docs", {"owns": ["docs/**", "README.md"]})
    pack = {"id": stack_id, "name": f"{stack_id} (draft)", "tier": "experimental", "kind": "custom",
            "description": (description or f"Drafted from {repo.name if repo else 'a description'}")[:300],
            "layers": {k: {"framework": v.get("framework", v["language"])} for k, v in toolchain.items()},
            "toolchain": toolchain, "lanes": lanes}
    return {"stack": pack, "yaml": yaml.safe_dump(pack, sort_keys=False, allow_unicode=True),
            "problems": validate(pack), "languages": found_langs}


def _layer(lang: str, integration: str, e2e: str = "TODO: end-to-end tests", container: str | None = None) -> dict:
    return {"language": lang, "framework": f"TODO: {lang} framework", "integration": integration, "e2e": e2e,
            "build": f"TODO: build command for {lang}",
            "container": container or "TODO: distroless or minimal non-root image"}
