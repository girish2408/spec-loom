"""Code-analysis toolchain: SARIF/OSV/ZAP parsing, thresholds, fail-closed behaviour (enterprise.md §9.5)."""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from specloom import analysis

TOOLCHAIN = {
    "sast": {"semgrep": {"rulesets": ["p/owasp-top-ten"], "fail_on": "error"}, "bandit": {"fail_on": "medium"}},
    "sca": {"osv-scanner": {"fail_on": "high"}, "trivy-fs": {"fail_on": "high"}},
    "secrets": {"gitleaks": {"fail_on": "any"}},
    "iac": {"hadolint": {"fail_on": "error"}},
    "supply_chain": {"sbom": "cyclonedx", "licenses_denied": ["AGPL-3.0-only"]},
}


def sarif(results: list[dict], rules: list[dict] | None = None) -> str:
    return json.dumps({"runs": [{"tool": {"driver": {"name": "x", "rules": rules or []}}, "results": results}]})


def result(rule: str, level: str = "warning", uri: str = "app.py", line: int = 3, **props) -> dict:
    return {"ruleId": rule, "level": level, "message": {"text": f"{rule} found"}, "properties": props,
            "locations": [{"physicalLocation": {"artifactLocation": {"uri": uri}, "region": {"startLine": line}}}]}


class FakeShell:
    """Plays the sandbox: writes the report each tool would write, records the commands."""

    def __init__(self, product: Path, outputs: dict[str, str], missing: tuple[str, ...] = ()):
        self.product, self.outputs, self.missing, self.commands = product, outputs, missing, []

    async def __call__(self, cmd: str, cwd: Path, timeout: int = 0, env_names=None, label: str = "") -> tuple[int, str]:
        self.commands.append(cmd)
        if label in self.missing:
            return 127, f"{label}: command not found"
        for rel, body in self.outputs.items():
            if label.split("-")[0] in rel:
                path = self.product / rel
                path.parent.mkdir(parents=True, exist_ok=True)
                path.write_text(body, encoding="utf-8")
        return 0, ""


async def _emit(level: str, msg: str) -> None:
    return None


@pytest.fixture()
def product(tmp_path: Path) -> Path:
    (tmp_path / "app.py").write_text("print('hi')\n")
    (tmp_path / "Dockerfile").write_text("FROM python:3.12-slim\n")
    return tmp_path


def test_cvss_and_threshold_mapping():
    assert [analysis.cvss_to_severity(s) for s in (9.8, 7.5, 5.0, 2.0, 0)] == ["critical", "high", "medium", "low", "info"]
    findings = [analysis.Finding("t", sev, "r", "f", "m") for sev in ("low", "medium", "high", "critical")]
    assert len(analysis.blocking(findings, "high")) == 2
    assert len(analysis.blocking(findings, "medium")) == 3
    assert len(analysis.blocking(findings, "any")) == 4


def test_sarif_uses_security_severity_over_level(tmp_path: Path):
    path = tmp_path / "t.sarif"
    path.write_text(sarif([result("CVE-1", "warning", **{"security-severity": "9.1"}), result("style", "note")]))
    found = analysis.parse_sarif(path, "trivy")
    assert [f.severity for f in found] == ["critical", "info"]
    assert found[0].location == "app.py:3"


async def test_clean_product_passes_and_writes_reports(product: Path):
    empty = sarif([])
    sh = FakeShell(product, {"docs/security/sarif/gitleaks.sarif": empty, "docs/security/sarif/semgrep.sarif": empty,
                             "docs/security/sarif/bandit.sarif": empty, "docs/security/sarif/trivy.sarif": empty,
                             "docs/security/sarif/hadolint.sarif": empty, "docs/security/osv.json": '{"results": []}',
                             "docs/security/sbom.cdx.json": '{"components": []}'})
    results = await analysis.run_static(product, TOOLCHAIN, sh, _emit, docker_sandbox=True, simulated=False)
    assert {r.tool for r in results} == {"gitleaks", "semgrep", "bandit", "osv-scanner", "trivy-fs", "hadolint", "sbom"}
    ok, summary = analysis.summarise(results)
    assert ok, summary
    assert sh.commands[0].startswith("gitleaks")  # secrets first, before any report exists
    assert any("--config p/owasp-top-ten" in c for c in sh.commands)


async def test_blocking_findings_fail_and_lower_ones_are_reported(product: Path):
    sh = FakeShell(product, {
        "docs/security/sarif/semgrep.sarif": sarif([result("sqli", "error"), result("weak-hash", "warning")]),
        "docs/security/sarif/gitleaks.sarif": sarif([result("aws-key", "error", uri="cfg.py")]),
        "docs/security/osv.json": json.dumps({"results": [{"source": {"path": "package-lock.json"}, "packages": [
            {"package": {"name": "lodash", "version": "4.17.20"}, "groups": [{"ids": ["GHSA-x"], "max_severity": "7.4"}]}]}]}),
        "docs/security/sbom.cdx.json": json.dumps({"components": [
            {"name": "evil", "version": "1", "licenses": [{"license": {"id": "AGPL-3.0-only"}}]}]}),
    })
    results = await analysis.run_static(product, TOOLCHAIN, sh, _emit, docker_sandbox=True, simulated=False)
    by = {r.tool: r for r in results}
    assert by["semgrep"].status == "failed" and len(by["semgrep"].blocking) == 1  # warning is below "error"
    assert by["gitleaks"].status == "failed"
    assert by["osv-scanner"].status == "failed"
    assert by["sbom"].status == "failed" and "AGPL" in by["sbom"].blocking[0].message
    ok, summary = analysis.summarise(results)
    assert not ok and "sqli" in summary and "lodash" in summary
    report = analysis.report_markdown(results, ["OWASP Top 10:2025"])
    assert "weak-hash" in report.split("## Other findings")[1]


async def test_missing_tool_fails_closed(product: Path):
    sh = FakeShell(product, {}, missing=("semgrep",))
    results = await analysis.run_static(product, {"sast": {"semgrep": {}}}, sh, _emit, docker_sandbox=True, simulated=False)
    assert results[0].status == "error"
    assert not analysis.summarise(results)[0]
    local = await analysis.run_static(product, {"sast": {"semgrep": {}}}, sh, _emit, docker_sandbox=False,
                                      simulated=False)
    assert local[0].status == "error" or local[0].status == "passed"  # depends on whether semgrep is on this machine


async def test_simulated_runs_skip_tools(product: Path):
    sh = FakeShell(product, {})
    results = await analysis.run_static(product, TOOLCHAIN, sh, _emit, docker_sandbox=True, simulated=True)
    assert all(r.status == "skipped" for r in results) and not sh.commands
    assert analysis.summarise(results)[0]


async def test_custom_commercial_tool_exit_code_decides(product: Path):
    chain = {"custom": [{"name": "checkmarx", "category": "sast", "run": "cx scan", "env": ["CX_TOKEN"]}]}

    async def failing(cmd, cwd, timeout=0, env_names=None, label=""):
        assert env_names == ["CX_TOKEN"]  # only the key that tool needs reaches the sandbox
        return 1, "2 high findings"

    results = await analysis.run_static(product, chain, failing, _emit, docker_sandbox=True, simulated=False)
    assert results[0].status == "failed"


def test_zap_report_parsing(tmp_path: Path):
    path = tmp_path / "zap.json"
    path.write_text(json.dumps({"site": [{"@name": "http://app", "alerts": [
        {"pluginid": "10038", "name": "CSP header not set", "riskcode": "2", "cweid": "693",
         "instances": [{"uri": "http://app/"}]},
        {"pluginid": "40012", "name": "XSS (reflected)", "riskcode": "3", "cweid": "79",
         "instances": [{"uri": "http://app/q"}]}]}]}))
    found = analysis.parse_zap(path)
    assert [f.severity for f in found] == ["medium", "high"]
    assert len(analysis.blocking(found, "high")) == 1


def test_packs_declare_the_full_toolchain():
    from specloom.packs import get_guardrails

    for pack in ("default-secure", "enterprise-azure"):
        chain = get_guardrails(pack)["security"]["toolchain"]
        for category in ("sast", "sca", "secrets", "iac", "supply_chain", "dast"):
            assert chain.get(category), (pack, category)
