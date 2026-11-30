"""Code analysis toolchain for products (guardrail pack `security.toolchain`; docs/specs/enterprise.md §9.5).

Open-source equivalents of what large tech companies and banks run, enforced by the security gate:

    SAST          Semgrep (OWASP Top 10, CWE Top 25, language rule sets), Bandit (Python)
    SCA           OSV-Scanner (every lockfile), Trivy filesystem (dependencies, misconfiguration, secrets)
    Secrets       gitleaks (files and git history)
    IaC           Checkov (infra policy gate), hadolint (Dockerfiles)
    Supply chain  CycloneDX SBOM (syft) + licence policy
    DAST          OWASP ZAP baseline against the first live environment (dast gate)
    Custom        any command a company adds (Checkmarx, Veracode, Snyk, SonarQube…), with its own key

Every tool writes SARIF (or JSON) into the product's docs/security/, and docs/security/code-analysis.md summarises
the result, so reviewers and the product's own CI see exactly what the gate saw.
"""

from __future__ import annotations

import json
import re
import shutil
from collections.abc import Awaitable, Callable
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

SEC_DIR = "docs/security"
SARIF_DIR = f"{SEC_DIR}/sarif"
RANK = {"info": 0, "note": 0, "none": 0, "low": 1, "warning": 2, "medium": 2, "moderate": 2, "error": 3, "high": 3,
        "critical": 4}
SKIP = "node_modules,.git,.venv,venv,dist,build,.next,docs/security"

Shell = Callable[..., Awaitable[tuple[int, str]]]
Emit = Callable[[str, str], Awaitable[None]]


@dataclass
class Finding:
    tool: str
    severity: str
    rule: str
    location: str
    message: str

    def render(self) -> str:
        return f"[{self.tool} {self.severity}] {self.rule} at {self.location}: {self.message}"


@dataclass
class ToolResult:
    tool: str
    category: str
    status: str = "passed"  # passed | failed | skipped | error
    findings: list[Finding] = field(default_factory=list)
    blocking: list[Finding] = field(default_factory=list)
    note: str = ""
    output: str | None = None


# ---------------------------------------------------------------------------- parsing


def cvss_to_severity(score: float) -> str:
    if score >= 9.0:
        return "critical"
    if score >= 7.0:
        return "high"
    if score >= 4.0:
        return "medium"
    return "low" if score > 0 else "info"


def parse_sarif(path: Path, tool: str) -> list[Finding]:
    if not path.is_file():
        return []
    try:
        data = json.loads(path.read_text("utf-8") or "{}")
    except json.JSONDecodeError:
        return []
    out: list[Finding] = []
    for run in data.get("runs", []):
        rules = {r.get("id"): r for r in (run.get("tool", {}).get("driver", {}).get("rules") or [])}
        for res in run.get("results", []) or []:
            rule = rules.get(res.get("ruleId"), {})
            score = (res.get("properties") or {}).get("security-severity") or \
                (rule.get("properties") or {}).get("security-severity")
            if score is not None:
                try:
                    severity = cvss_to_severity(float(score))
                except (TypeError, ValueError):
                    severity = "medium"
            else:
                severity = {"error": "error", "warning": "warning", "note": "info", "none": "info"}.get(
                    res.get("level") or (rule.get("defaultConfiguration") or {}).get("level", "warning"), "warning")
            loc = "?"
            for location in res.get("locations") or []:
                phys = location.get("physicalLocation") or {}
                uri = (phys.get("artifactLocation") or {}).get("uri", "?")
                line = (phys.get("region") or {}).get("startLine")
                loc = f"{uri}:{line}" if line else uri
                break
            text = ((res.get("message") or {}).get("text") or rule.get("shortDescription", {}).get("text") or "")
            out.append(Finding(tool, severity, str(res.get("ruleId") or "?"), loc, " ".join(text.split())[:220]))
    return out


def parse_osv(path: Path) -> list[Finding]:
    if not path.is_file():
        return []
    try:
        data = json.loads(path.read_text("utf-8") or "{}")
    except json.JSONDecodeError:
        return []
    out = []
    for result in data.get("results", []) or []:
        source = (result.get("source") or {}).get("path", "?")
        for pkg in result.get("packages", []) or []:
            name = (pkg.get("package") or {}).get("name", "?")
            version = (pkg.get("package") or {}).get("version", "")
            for group in pkg.get("groups", []) or []:
                try:
                    severity = cvss_to_severity(float(group.get("max_severity") or 0))
                except (TypeError, ValueError):
                    severity = "medium"
                if severity == "info":
                    severity = "medium"  # no score published yet: treat as medium, not as harmless
                ids = ", ".join(group.get("ids", [])[:3])
                out.append(Finding("osv-scanner", severity, ids or "?", source, f"{name} {version}"))
    return out


def license_findings(sbom: Path, denied: list[str]) -> list[Finding]:
    if not sbom.is_file() or not denied:
        return []
    try:
        data = json.loads(sbom.read_text("utf-8") or "{}")
    except json.JSONDecodeError:
        return []
    deny = {d.lower() for d in denied}
    out = []
    for comp in data.get("components", []) or []:
        names: set[str] = set()
        for entry in comp.get("licenses", []) or []:
            lic = entry.get("license") or {}
            names.add(str(lic.get("id") or lic.get("name") or ""))
            if entry.get("expression"):
                names |= {p.strip("() ") for p in str(entry["expression"]).replace(" OR ", " AND ").split(" AND ")}
        bad = sorted(n for n in names if n.lower() in deny)
        if bad:
            out.append(Finding("licence-policy", "high", bad[0], f"{comp.get('name')}@{comp.get('version', '')}",
                               f"licence {', '.join(bad)} is not allowed by the guardrails"))
    return out


def blocking(findings: list[Finding], fail_on: str) -> list[Finding]:
    if fail_on == "any":
        return list(findings)
    floor = RANK.get(str(fail_on).lower(), 3)
    return [f for f in findings if RANK.get(f.severity, 2) >= floor]


# ---------------------------------------------------------------------------- licence / IP on generated code

COPYLEFT = re.compile(r"SPDX-License-Identifier:\s*(?:\(?\s*)?((?:A|L)?GPL-[\w.+-]+|SSPL-[\w.]+|EUPL-[\w.]+|"
                      r"CC-BY-SA-[\w.]+|OSL-[\w.]+)|GNU (?:Affero |Lesser )?General Public License", re.I)
COPYRIGHT = re.compile(r"Copyright\s*(?:\(c\)|©)\s*(?:\d{4}(?:\s*[-,]\s*\d{4})*)\s+([^\n*]{3,80})", re.I)
SOURCE_EXT = {".py", ".ts", ".tsx", ".js", ".jsx", ".java", ".kt", ".cs", ".go", ".rb", ".php", ".rs", ".swift",
              ".scala", ".c", ".cc", ".cpp", ".h", ".vue", ".sql", ".sh"}
IP_SKIP = {"node_modules", ".git", ".venv", "venv", "dist", "build", "vendor", "third_party", "target", ".next"}


def ip_findings(product: Path, owners: list[str]) -> list[Finding]:
    """Copyleft licence text, or a third party's copyright notice, inside code the agents wrote."""
    allowed = [o.lower() for o in owners]
    out: list[Finding] = []
    for path in product.rglob("*"):
        if path.suffix not in SOURCE_EXT or not path.is_file() or set(path.relative_to(product).parts) & IP_SKIP:
            continue
        try:
            head = path.read_text("utf-8", errors="ignore")[:6000]
        except OSError:
            continue
        rel = path.relative_to(product).as_posix()
        if m := COPYLEFT.search(head):
            out.append(Finding("ip-check", "high", (m.group(1) or "GPL").upper(), rel,
                               "copyleft licence text in generated code: remove it or get legal approval"))
        for holder in COPYRIGHT.findall(head):
            if not any(o in holder.lower() for o in allowed):
                out.append(Finding("ip-check", "medium", "third-party-copyright", rel,
                                   f"copyright notice for '{holder.strip()[:60]}': check where this code came from"))
    return out


# ---------------------------------------------------------------------------- running


def select_tools(toolchain: dict[str, Any], wanted: set[str]) -> dict[str, Any]:
    """Keep only the named tools (`sbom` keeps supply_chain; custom tools by name)."""
    out: dict[str, Any] = {}
    for category, tools in toolchain.items():
        if category == "supply_chain":
            if "sbom" in wanted:
                out[category] = tools
        elif category == "custom":
            out[category] = [t for t in tools or [] if t.get("name") in wanted]
        elif isinstance(tools, dict):
            kept = {name: cfg for name, cfg in tools.items() if name in wanted}
            if kept:
                out[category] = kept
    return out


def _has(product: Path, pattern: str) -> bool:
    return any(p for p in product.rglob(pattern) if "node_modules" not in p.parts and ".git" not in p.parts)


async def run_static(product: Path, toolchain: dict[str, Any], sh: Shell, emit: Emit, docker_sandbox: bool,
                     simulated: bool) -> list[ToolResult]:
    """Run every configured static analyser in the sandbox and return one result per tool."""
    (product / SARIF_DIR).mkdir(parents=True, exist_ok=True)
    results: list[ToolResult] = []
    sast = toolchain.get("sast") or {}
    sca = toolchain.get("sca") or {}
    secrets = toolchain.get("secrets") or {}
    iac = toolchain.get("iac") or {}
    chain = toolchain.get("supply_chain") or {}
    plan: list[tuple[str, str, str, dict[str, Any], str]] = []  # tool, category, binary, config, command

    if "gitleaks" in secrets:  # first, before any report file exists
        cfg = secrets["gitleaks"] or {}
        history = "" if cfg.get("history", True) and (product / ".git").exists() else "--no-git "
        plan.append(("gitleaks", "secrets", "gitleaks", cfg,
                     f"gitleaks detect --source . {history}--redact --exit-code 0 --report-format sarif "
                     f"--report-path {SARIF_DIR}/gitleaks.sarif"))
    if "semgrep" in sast:
        cfg = sast["semgrep"] or {}
        configs = " ".join(f"--config {r}" for r in cfg.get("rulesets", ["p/owasp-top-ten"]))
        excludes = " ".join(f"--exclude {d}" for d in SKIP.split(","))
        plan.append(("semgrep", "sast", "semgrep", cfg,
                     f"semgrep scan --metrics=off --disable-version-check {configs} {excludes} --sarif "
                     f"--output {SARIF_DIR}/semgrep.sarif ."))
    if "bandit" in sast and _has(product, "*.py"):
        plan.append(("bandit", "sast", "bandit", sast["bandit"] or {},
                     f"bandit -q -r . -x ./node_modules,./.venv,./tests -f sarif -o {SARIF_DIR}/bandit.sarif --exit-zero"))
    if "osv-scanner" in sca:
        plan.append(("osv-scanner", "sca", "osv-scanner", sca["osv-scanner"] or {},
                     f"osv-scanner --format json --output {SEC_DIR}/osv.json -r . || true"))
    if "trivy-fs" in sca:
        cfg = sca["trivy-fs"] or {}
        unfixed = "--ignore-unfixed " if cfg.get("ignore_unfixed", True) else ""
        plan.append(("trivy-fs", "sca", "trivy", cfg,
                     f"trivy fs --quiet --scanners vuln,misconfig,secret {unfixed}--skip-dirs {SKIP} "
                     f"--format sarif --output {SARIF_DIR}/trivy.sarif ."))
    if "hadolint" in iac and _has(product, "Dockerfile*"):
        plan.append(("hadolint", "iac", "hadolint", iac["hadolint"] or {},
                     "find . -name 'Dockerfile*' -not -path '*/node_modules/*' -print0 | "
                     f"xargs -0 -r hadolint --no-fail -f sarif > {SARIF_DIR}/hadolint.sarif"))
    if chain.get("sbom"):
        plan.append(("sbom", "supply_chain", "syft", chain,
                     f"syft dir:. -q --exclude ./node_modules/** -o cyclonedx-json={SEC_DIR}/sbom.cdx.json"))
    if "sonarqube" in sast:  # native connector: the scanner waits for the quality gate and fails with it
        cfg = sast["sonarqube"] or {}
        key = cfg.get("project_key") or product.name
        plan.append(("sonarqube", "sast", "" if cfg.get("mode") == "gate_only" else "sonar-scanner",
                     {**cfg, "env": [cfg.get("url_env", "SONAR_HOST_URL"), cfg.get("token_env", "SONAR_TOKEN")]},
                     f"sonar-scanner -Dsonar.projectKey={key} -Dsonar.host.url=${cfg.get('url_env', 'SONAR_HOST_URL')} "
                     f"-Dsonar.token=${cfg.get('token_env', 'SONAR_TOKEN')} -Dsonar.qualitygate.wait=true "
                     "-Dsonar.qualitygate.timeout=600 -Dsonar.exclusions=docs/**,**/node_modules/**"))
    if chain.get("ip_check") is not None:
        plan.append(("ip-check", "supply_chain", "", chain.get("ip_check") or {}, ""))
    for custom in toolchain.get("custom") or []:
        plan.append((str(custom.get("name", "custom")), str(custom.get("category", "custom")), "", custom,
                     str(custom.get("run", "true"))))

    for tool, category, binary, cfg, command in plan:
        result = ToolResult(tool, category)
        if simulated:
            result.status, result.note = "skipped", "simulated run (no real code)"
            results.append(result)
            continue
        if binary and not docker_sandbox and not shutil.which(binary):
            result.status, result.note = "error", f"`{binary}` is not installed (fails closed; it ships in the sandbox image)"
            results.append(result)
            continue
        if tool == "ip-check":  # built in, no sandbox command
            result.findings = ip_findings(product, list(cfg.get("owners", [])) + [product.name])
            result.blocking = blocking(result.findings, str(cfg.get("fail_on", "high")))
            result.status = "failed" if result.blocking else "passed"
            results.append(result)
            continue
        await emit("info", f"$ {tool} ({category})")
        code, out = await sh(command, product, timeout=1800, env_names=list(cfg.get("env", [])), label=tool)
        if code in (126, 127):
            result.status, result.note = "error", f"`{binary or tool}` not found in the sandbox (fails closed)"
        elif tool == "osv-scanner":
            result.findings = parse_osv(product / SEC_DIR / "osv.json")
        elif tool == "sbom":
            result.output = f"{SEC_DIR}/sbom.cdx.json"
            result.findings = license_findings(product / SEC_DIR / "sbom.cdx.json", list(cfg.get("licenses_denied", [])))
            if code != 0:
                result.status, result.note = "error", f"SBOM generation failed: {out[-300:]}"
        elif binary:
            sarif = product / SARIF_DIR / f"{'trivy' if tool == 'trivy-fs' else tool}.sarif"
            result.output = str(sarif.relative_to(product))
            result.findings = parse_sarif(sarif, tool)
            if code != 0 and not result.findings and not sarif.is_file():
                result.status, result.note = "error", f"exit {code}: {out[-300:]}"
        elif tool == "sonarqube" and cfg.get("mode") == "gate_only":
            result.status, result.note = sonar_gate(cfg)
        elif tool == "sonarqube":
            if code != 0:
                result.status, result.note = "failed", f"SonarQube quality gate failed or did not finish: {out[-400:]}"
        else:  # custom command: its exit code decides; an optional SARIF file adds the details
            if cfg.get("sarif"):
                result.findings = parse_sarif(product / str(cfg["sarif"]), tool)
            if code != 0:
                result.status, result.note = "failed", f"exit {code}: {out[-300:]}"
        fail_on = "high" if tool == "sbom" else str(cfg.get("fail_on", "high"))
        result.blocking = blocking(result.findings, fail_on)
        if result.status == "passed" and result.blocking:
            result.status = "failed"
        results.append(result)
    return results


def sonar_gate(cfg: dict[str, Any]) -> tuple[str, str]:
    """gate_only mode: the company's CI already analyses with SonarQube; read the quality gate of this branch."""
    import os

    import httpx

    url = os.environ.get(str(cfg.get("url_env", "SONAR_HOST_URL")), "").rstrip("/")
    token = os.environ.get(str(cfg.get("token_env", "SONAR_TOKEN")), "")
    if not url.startswith("https://") or not token:
        return "error", "SonarQube gate_only needs SONAR_HOST_URL (https) and SONAR_TOKEN"
    params = {"projectKey": str(cfg.get("project_key", ""))}
    if cfg.get("branch"):
        params["branch"] = str(cfg["branch"])
    try:
        resp = httpx.get(f"{url}/api/qualitygates/project_status", params=params, auth=(token, ""), timeout=30)
        resp.raise_for_status()
        status = resp.json().get("projectStatus", {}).get("status", "NONE")
    except httpx.HTTPError as exc:
        return "error", f"SonarQube API: {exc}"
    return ("passed", "quality gate OK") if status == "OK" else ("failed", f"quality gate {status}")


def report_markdown(results: list[ToolResult], standards: list[str], title: str = "Code analysis") -> str:
    lines = [f"# {title}", "",
             "Written by SpecLoom's security gate. Standards: " + ("; ".join(standards) or "see the guardrail pack") + ".",
             "", "| Tool | Category | Status | Findings | Blocking | Report |", "|---|---|---|---|---|---|"]
    for r in results:
        lines.append(f"| {r.tool} | {r.category} | {r.status}{' — ' + r.note if r.note else ''} | {len(r.findings)} | "
                     f"{len(r.blocking)} | {('`' + r.output + '`') if r.output else ''} |")
    blockers = [f for r in results for f in r.blocking]
    lines += ["", f"## Blocking findings ({len(blockers)})", ""]
    lines += [f"- {f.render()}" for f in blockers[:200]] or ["- None."]
    others = [f for r in results for f in r.findings if f not in r.blocking]
    lines += ["", f"## Other findings ({len(others)}) — below the pack's threshold, fix when you touch the code", ""]
    lines += [f"- {f.render()}" for f in others[:200]] or ["- None."]
    return "\n".join(lines) + "\n"


def summarise(results: list[ToolResult]) -> tuple[bool, str]:
    failed = [r for r in results if r.status in ("failed", "error")]
    if not failed:
        ran = [r.tool for r in results if r.status == "passed"]
        skipped = [r.tool for r in results if r.status == "skipped"]
        return True, (f"Code analysis passed ({', '.join(ran) or 'no tools ran'})"
                      + (f"; skipped: {', '.join(skipped)}" if skipped else ""))
    lines = []
    for r in failed:
        lines.append(f"{r.tool} ({r.category}): {r.note or f'{len(r.blocking)} blocking finding(s)'}")
        lines += [f"  - {f.render()}" for f in r.blocking[:15]]
    return False, "Code analysis found problems — fix them in the code you own:\n" + "\n".join(lines)


# ---------------------------------------------------------------------------- DAST


def parse_zap(path: Path) -> list[Finding]:
    if not path.is_file():
        return []
    try:
        data = json.loads(path.read_text("utf-8") or "{}")
    except json.JSONDecodeError:
        return []
    names = {"3": "high", "2": "medium", "1": "low", "0": "info"}
    out = []
    for site in data.get("site", []) or []:
        for alert in site.get("alerts", []) or []:
            sev = names.get(str(alert.get("riskcode", "0")), "info")
            where = (alert.get("instances") or [{}])[0].get("uri", site.get("@name", "?"))
            out.append(Finding("zap", sev, f"{alert.get('pluginid', '?')} {alert.get('name', '')}".strip(), where,
                               f"{alert.get('count', len(alert.get('instances') or []))} instance(s); CWE-{alert.get('cweid', '?')}"))
    return out
