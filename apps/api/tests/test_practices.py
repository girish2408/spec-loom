"""The practice layer: packs that nothing checks are rejected, rules are evaluated and scored, stacks must declare a
full toolchain, drafts validate, and runtimes past end of life are blocked."""

from __future__ import annotations

import asyncio
import shutil
from datetime import date
from pathlib import Path

import pytest
import yaml

from specloom import eol, practices, stackspec
from specloom.packs import PackError, list_stacks

REPO = Path(__file__).resolve().parents[3]


def _packs(tmp_path: Path, monkeypatch, extra: dict[str, dict] | None = None) -> Path:
    root = tmp_path / "packs"
    shutil.copytree(REPO / "packs", root)
    for pid, pack in (extra or {}).items():
        folder = root / "practices" / pid
        folder.mkdir(parents=True, exist_ok=True)
        (folder / "pack.yaml").write_text(yaml.safe_dump(pack), encoding="utf-8")
        (folder / "steering.md").write_text(f"Steering for {pid}.\n", encoding="utf-8")
        (folder / "checklist.md").write_text("- [ ] item\n", encoding="utf-8")
    monkeypatch.setenv("SPECLOOM_PACKS_DIR", str(root))
    practices._load_all.cache_clear()
    stackspec._languages.cache_clear()
    return root


def _pack(rules: list[dict], **over) -> dict:
    return {"id": "fixture", "name": "Fixture", "version": "1.0.0", "standards": [{"id": "wcag", "version": "2.2"}],
            "applies_to": {"layers": ["web"]}, "rules": rules, **over}


def test_real_packs_load_and_every_rule_has_a_check():
    practices._load_all.cache_clear()
    packs = practices.load()
    assert packs, "practice packs ship with SpecLoom"
    for pack in packs:
        assert practices.validate_pack(pack, Path(pack["_dir"])) == []
        assert all(r["check"]["kind"] in practices.CHECK_KINDS for r in pack["rules"])


def test_a_rule_without_a_check_is_rejected(tmp_path, monkeypatch):
    _packs(tmp_path, monkeypatch, {"fixture": _pack([{"id": "FX-1", "title": "Be nice"}])})
    with pytest.raises(PackError, match="nothing checks"):
        practices.load()


def test_unknown_standard_and_bad_gate_are_rejected(tmp_path, monkeypatch):
    rule = {"id": "FX-1", "title": "x", "gate": "g.vibes", "check": {"kind": "exists", "paths": ["a"]}}
    _packs(tmp_path, monkeypatch, {"fixture": _pack([rule], standards=[{"id": "made-up", "version": "1"}])})
    with pytest.raises(PackError) as err:
        practices.load()
    assert "made-up" in str(err.value) and "g.vibes" in str(err.value)


def test_evaluate_scores_required_and_recommended(tmp_path, monkeypatch):
    rules = [
        {"id": "FX-1", "title": "has a lockfile", "check": {"kind": "exists", "paths": ["package-lock.json"]}},
        {"id": "FX-2", "title": "no eval", "check": {"kind": "absent", "paths": ["*.ts"], "pattern": r"\beval\("}},
        {"id": "FX-3", "title": "csp", "severity": "recommended",
         "check": {"kind": "contains", "paths": ["*.ts"], "pattern": "Content-Security-Policy"}},
        {"id": "FX-4", "title": "lint", "check": {"kind": "command", "run": "npm run lint"}},
        {"id": "FX-5", "title": "dast", "gate": "g.dast", "check": {"kind": "gate", "gate": "g.dast"}},
        {"id": "FX-6", "title": "mobile only", "when": {"layers": ["mobile"]},
         "check": {"kind": "exists", "paths": ["x"]}},
    ]
    _packs(tmp_path, monkeypatch, {"fixture": _pack(rules)})
    product = tmp_path / "p"
    (product / "src").mkdir(parents=True)
    (product / "package-lock.json").write_text("{}")
    (product / "src" / "a.ts").write_text("const x = eval('1')\n")
    scope = practices.Scope(layers={"web"})
    report = asyncio.run(practices.evaluate(product, scope, gate_results={"g.dast.dev": "passed"}))
    by = {r["rule"]: r for r in report["results"] if r["pack"] == "fixture"}
    assert by["FX-1"]["status"] == "passed"
    assert by["FX-2"]["status"] == "failed" and "src/a.ts:1" in by["FX-2"]["detail"]
    assert by["FX-3"]["status"] == "failed"
    assert by["FX-4"]["status"] == "not_run"
    assert by["FX-5"]["status"] == "passed"
    assert "FX-6" not in by
    assert report["by_pack"]["fixture"] == round(100 * 6 / 10, 1)  # FX-1 + FX-5 pass (3+3) of 3+3+1+3
    assert {r["rule"] for r in report["required_failed"]} >= {"FX-2"}

    async def runner(cmd: str) -> tuple[int, str]:
        return (0, "ok") if "lint" in cmd else (1, "boom")

    report = asyncio.run(practices.evaluate(product, scope, run=runner,
                                            org={"practices": {"exclude": {"FX-2": "legacy code, CR-014"}}}))
    by = {r["rule"]: r for r in report["results"] if r["pack"] == "fixture"}
    assert by["FX-4"]["status"] == "passed"
    assert by["FX-2"]["status"] == "excluded" and "CR-014" in by["FX-2"]["detail"]
    md = practices.report_markdown(report)
    assert "Practice conformance" in md and "FX-2" in md


def test_steering_is_per_task(tmp_path, monkeypatch):
    rule = {"id": "FX-1", "title": "x", "check": {"kind": "exists", "paths": ["a"]}}
    _packs(tmp_path, monkeypatch, {"fixture": _pack([rule], applies_to={"layers": ["web"], "tasks": ["build"]})})
    assert "Steering for fixture" in practices.steering_for(practices.Scope(layers={"web"}, task="build"))
    assert "Steering for fixture" not in practices.steering_for(practices.Scope(layers={"web"}, task="T02"))
    assert "Steering for fixture" not in practices.steering_for(practices.Scope(layers={"backend"}, task="build"))


def test_shipped_stacks_validate_and_matrix_is_current():
    stackspec._languages.cache_clear()
    for lang in {v["id"]: v for v in stackspec.languages().values()}.values():
        assert stackspec.validate_language(lang) == [], lang["id"]
    rows = stackspec.matrix(list_stacks(), REPO)
    assert all(r["supported"] for r in rows), [(r["id"], r["problems"]) for r in rows if not r["supported"]]
    import runpy

    mod = runpy.run_path(str(REPO / "scripts" / "gen_support_matrix.py"), run_name="not_main")
    assert (REPO / "docs/guide/support-matrix.md").read_text() == mod["render"](), \
        "run python scripts/gen_support_matrix.py"


def test_stack_without_toolchain_is_not_supported():
    problems = stackspec.validate({"id": "x", "tier": "community", "lanes": {}})
    assert problems and "toolchain" in problems[0]
    bad = {"id": "y", "tier": "certified", "toolchain": {"backend": {"language": "go", "framework": "chi",
                                                                      "integration": "n/a", "e2e": "TODO"}}}
    problems = stackspec.validate(bad, REPO)
    text = "\n".join(problems)
    assert "build not declared" in text and "e2e is still a TODO" in text and "without a reason" in text
    assert "golden project" in text


def test_draft_from_description_and_repo(tmp_path):
    result = stackspec.draft("Go chi API with a React SPA and a Flutter app", stack_id="acme")
    assert result["stack"]["tier"] == "experimental"
    assert {"go", "typescript", "dart"} <= set(result["languages"])
    assert set(result["stack"]["toolchain"]) == {"backend", "web", "mobile"}
    assert any("TODO" in p for p in result["problems"])  # honest: a draft is not supported until filled in
    repo = tmp_path / "repo"
    (repo / "api").mkdir(parents=True)
    (repo / "api" / "go.mod").write_text("module x\n\ngo 1.27\n")
    assert "go" in stackspec.draft("", repo, "r")["languages"]


def test_eol_detection_and_blocking(tmp_path):
    p = tmp_path / "p"
    (p / "services/api").mkdir(parents=True)
    (p / "apps/web").mkdir(parents=True)
    (p / "services/api/Api.csproj").write_text("<Project><PropertyGroup><TargetFramework>net8.0</TargetFramework>"
                                               "</PropertyGroup></Project>")
    (p / "services/api/Dockerfile").write_text("FROM python:3.9-slim\nFROM node:22-alpine\n")
    (p / "apps/web/package.json").write_text('{"engines": {"node": ">=21"}, "dependencies": {"@angular/core": "^18.2.0"}}')
    (p / ".python-version").write_text("3.12.4\n")
    (p / "pom.xml").write_text("<project><properties><java.version>23</java.version></properties></project>")
    found = eol.detect(p)
    got = {(f["product"], f["cycle"]) for f in found}
    assert {("dotnet", "8.0"), ("python", "3.9"), ("python", "3.12"), ("nodejs", "21"), ("angular", "18"),
            ("eclipse-temurin", "23"), ("nodejs", "22")} <= got
    problems = {(x["product"], x["cycle"]) for x in eol.check(found, today=date(2026, 11, 30))}
    assert ("dotnet", "8.0") in problems and ("python", "3.9") in problems and ("angular", "18") in problems
    assert ("eclipse-temurin", "23") in problems  # not LTS
    assert ("nodejs", "21") in problems  # odd release
    assert ("python", "3.12") not in problems and ("nodejs", "22") not in problems
    for s in list_stacks():
        assert eol.check_stack(s, today=date(2026, 11, 30)) == [], s["id"]


def test_refresh_eol_reports_and_rewrites(tmp_path, monkeypatch, capsys):
    import runpy

    mod = runpy.run_path(str(REPO / "scripts" / "refresh_eol.py"), run_name="not_main")
    copy = tmp_path / "standards.yaml"
    copy.write_text((REPO / "packs" / "standards.yaml").read_text())
    live = {"python": {"3.12": date(2028, 10, 31), "3.16": date(2032, 10, 31)}}
    mod["main"].__globals__["STANDARDS"] = copy
    mod["main"].__globals__["fetch"] = lambda product: live.get(product) or {"1": False}
    monkeypatch.setattr("sys.argv", ["refresh_eol.py", "--write"])
    mod["main"]()
    out = capsys.readouterr().out
    assert "python 3.16: new cycle" in out
    data = yaml.safe_load(copy.read_text())
    assert str(data["runtimes"]["python"]["cycles"]["3.16"]) == "2032-10-31"
    assert data["runtimes"]["go"]["cycles"]["1"] is False
    assert "3.12" in data["runtimes"]["python"]["cycles"]


def test_stack_draft_endpoint_confines_source_folder(isolated_env, tmp_path, monkeypatch):
    from fastapi.testclient import TestClient

    from specloom import config
    from specloom.main import app

    sources = tmp_path / "sources"
    (sources / "shop" / "api").mkdir(parents=True)
    (sources / "shop" / "api" / "go.mod").write_text("module x\n\ngo 1.27\n")
    monkeypatch.setenv("SPECLOOM_SOURCES_ROOT", str(sources))
    config.get_settings.cache_clear() if hasattr(config.get_settings, "cache_clear") else None
    with TestClient(app) as client:
        ok = client.post("/stacks/draft", json={"id": "shop", "source_path": "shop"})
        assert ok.status_code == 200, ok.text
        assert "go" in ok.json()["languages"]
        for bad in ("../etc", "shop/../..", "/etc"):
            assert client.post("/stacks/draft", json={"source_path": bad}).status_code == 422
        assert client.post("/stacks/draft", json={"source_path": "missing"}).status_code == 404
        assert client.post("/stacks/draft", json={}).status_code == 422


def test_certified_check_needs_the_repo_benchmarks_folder_only(tmp_path):
    stack = {"id": "standard", "tier": "certified", "toolchain": {}}
    full = dict(next(s for s in list_stacks() if s["id"] == "standard"))
    assert stackspec.validate(full, tmp_path) == []  # installed package: no benchmarks/ folder
    (tmp_path / "benchmarks" / "golden-projects").mkdir(parents=True)
    assert any("golden project" in p for p in stackspec.validate({**full, "id": "nope"}, tmp_path))
    assert stack["tier"] == "certified"
