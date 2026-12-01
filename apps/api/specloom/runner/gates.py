"""Automated gates (Article V). Every gate fails closed when it cannot run."""

from __future__ import annotations

import asyncio
import fnmatch
import json
import os
import re
import shutil
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Any
from urllib.parse import urlparse

import httpx
import yaml

from .. import workspace
from ..harness.base import Emit

SPEC = "docs/spec"
MAX_SCAN_BYTES = 2_000_000


@dataclass
class GateContext:
    product_dir: Path
    source_dir: Path | None
    params: dict[str, Any]
    stack: dict[str, Any]
    guardrails: dict[str, Any]
    org: dict[str, Any]
    simulated: bool
    branch: str | None
    run_results: dict[str, str]  # node key -> status
    run_id: int | None = None
    tenant: str = "default"


@dataclass
class GateResult:
    ok: bool
    summary: str


async def run_gate(check: str, ctx: GateContext, emit: Emit) -> GateResult:
    fn = _GATES.get(check)
    if fn is None:
        return GateResult(False, f"Unknown gate '{check}' (fails closed)")
    return await fn(ctx, emit)


async def _spec_consistency(ctx: GateContext, emit: Emit) -> GateResult:
    missing = [f for f in ctx.params.get("required_files", []) if not _non_empty(ctx.product_dir / f)]
    if missing:
        return GateResult(False, f"Missing or empty spec files: {', '.join(missing)}")
    prd = ctx.product_dir / SPEC / "prd.md"
    features = ctx.params.get("features") or []
    if prd.exists() and features:
        text = prd.read_text("utf-8", errors="replace").lower()
        uncovered = [f for f in features if f.lower()[:24] not in text]
        if uncovered:
            return GateResult(False, f"PRD does not cover: {', '.join(uncovered)}")
    challenge = ctx.product_dir / SPEC / "adr-challenge.md"
    if challenge.exists():
        broken = re.findall(r"^\s*[-*]?\s*\**holds\**\s*:\s*\**\s*no\b[^\n]*",
                            challenge.read_text("utf-8", errors="replace"), re.I | re.M)
        if broken:
            return GateResult(False, "The adversarial review found decisions that do not hold — revise the ADRs or "
                                     "answer each challenge in the ADR:\n" + "\n".join(f"- {b}" for b in broken[:10]))
    await emit("info", "All required spec files present and consistent")
    return GateResult(True, "Spec consistent")


async def _contract_freeze(ctx: GateContext, emit: Emit) -> GateResult:
    missing = [f for f in ctx.params.get("required_files", []) if not _non_empty(ctx.product_dir / f)]
    if missing:
        return GateResult(False, f"Contracts missing: {', '.join(missing)}")
    version = ctx.product_dir / SPEC / "contracts" / "VERSION"
    version.parent.mkdir(parents=True, exist_ok=True)
    version.write_text("1.0.0\n", encoding="utf-8")
    await workspace.commit_paths(ctx.product_dir, [f"{SPEC}/contracts/**"], "spec: freeze contracts v1.0.0")
    await emit("info", "Contracts frozen at v1.0.0")
    return GateResult(True, "Contracts frozen v1.0.0")


async def _test_suite(ctx: GateContext, emit: Emit) -> GateResult:
    if ctx.simulated:
        await emit("warn", "Simulated harness: no runnable code was generated, so test execution is skipped")
        return GateResult(True, "Skipped (simulated run)")
    lanes = ctx.params.get("lanes", [])
    lane_cfg = ctx.stack.get("lanes", {})
    ran = 0
    for lane in lanes:
        cmd = lane_cfg.get(lane, {}).get("test")
        owns = lane_cfg.get(lane, {}).get("owns", [])
        root_dir = owns[0].split("*")[0].rstrip("/") if owns else ""
        if not cmd:
            continue
        if root_dir and not (ctx.product_dir / root_dir).exists():
            return GateResult(False, f"Lane '{lane}' produced no code at {root_dir}/ (fails closed)")
        await emit("info", f"[{lane}] $ {cmd}")
        code, out = await _sh(cmd, ctx.product_dir)
        for line in out.splitlines()[-15:]:
            await emit("debug", f"[{lane}] {line}")
        if code != 0:
            tail = "\n".join(out.splitlines()[-40:])
            return GateResult(False, f"Tests failed in lane '{lane}' (exit {code}). Last output:\n{tail}")
        ran += 1
    if ran == 0:
        return GateResult(False, "No test commands could run (fails closed)")
    return GateResult(True, f"All tests passed in {ran} lane(s)")


def _scan(root: Path, rules: list[dict], exclude: list[str]) -> list[str]:
    compiled = [(r["id"], re.compile(r["pattern"]), list(r.get("files") or [])) for r in rules]
    findings: list[str] = []
    for path in root.rglob("*"):
        if not path.is_file() or ".git" in path.parts:
            continue
        rel = str(path.relative_to(root))
        if any(fnmatch.fnmatch(rel, pattern) for pattern in exclude):
            continue
        try:
            if path.stat().st_size > MAX_SCAN_BYTES:
                continue
            text = path.read_text("utf-8", errors="ignore")
        except OSError:
            continue
        for rule_id, regex, only in compiled:
            if only and not any(fnmatch.fnmatch(rel, f) or fnmatch.fnmatch(path.name, f) for f in only):
                continue  # rule applies to some file types only (e.g. *.tf, *.bicep)
            if regex.search(text):
                findings.append(f"{rule_id}: {rel}")
    return findings


async def _security_scan(ctx: GateContext, emit: Emit) -> GateResult:
    """Built-in policy rules + Trojan Source + the pack's code-analysis toolchain (analysis.py)."""
    from .. import analysis, injection
    from ..sandbox import get_sandbox

    rules = ctx.guardrails.get("policy_rules", [])
    findings = await asyncio.to_thread(_scan, ctx.product_dir, rules, ctx.guardrails.get("policy_exclude", []))
    findings += [f"tracked-secret-or-state: {f} must never be committed" for f in
                 await asyncio.to_thread(workspace.tracked_forbidden, ctx.product_dir)]
    findings += [f"hidden-unicode: {f.render()}" for f in
                 await asyncio.to_thread(injection.scan, ctx.product_dir, True)]
    for finding in findings[:20]:
        await emit("error", finding)

    security = ctx.guardrails.get("security", {})
    toolchain = security.get("toolchain") or {}

    async def sh(cmd: str, cwd: Path, timeout: int = 1800, env_names: list[str] | None = None,
                 label: str = "gate") -> tuple[int, str]:
        return await _sh(cmd, cwd, timeout=timeout, env_names=env_names, label=label, tenant=ctx.tenant)

    results = await analysis.run_static(ctx.product_dir, toolchain, sh, emit,
                                        docker_sandbox=get_sandbox().mode == "docker", simulated=ctx.simulated)
    report = ctx.product_dir / analysis.SEC_DIR / "code-analysis.md"
    report.parent.mkdir(parents=True, exist_ok=True)
    report.write_text(analysis.report_markdown(results, list(security.get("standards", []))), encoding="utf-8")
    await _commit_reports(ctx.product_dir, [f"{analysis.SEC_DIR}/**"], "security: code analysis report")
    ok, summary = analysis.summarise(results)
    if findings:
        detail = "\n".join(f"- {f}" for f in findings[:30])
        return GateResult(False, f"{len(findings)} policy finding(s) (rule: file):\n{detail}"
                                 + ("" if ok else "\n\n" + summary))
    if not ok:
        return GateResult(False, summary)
    await emit("info", f"{len(rules)} policy rule(s) checked; {summary}")
    return GateResult(True, f"No policy findings. {summary}. Report: {analysis.SEC_DIR}/code-analysis.md")


async def _commit_reports(product: Path, paths: list[str], message: str) -> None:
    """Reports are evidence: commit them when the product is a repository (it always is in a real run)."""
    if (product / ".git").exists():
        await workspace.commit_paths(product, paths, message)


async def _dast(ctx: GateContext, emit: Emit) -> GateResult:
    """OWASP ZAP baseline scan against the live environment (passive + spider); fails on the pack's threshold."""
    from .. import analysis
    from ..sandbox import Sandbox, _docker, get_sandbox

    env = ctx.params.get("environment", "staging")
    cfg = ((ctx.guardrails.get("security", {}).get("toolchain") or {}).get("dast") or {}).get("zap-baseline")
    if cfg is None:
        return GateResult(True, "DAST not configured in the guardrail pack")
    outputs = read_outputs(ctx.product_dir, env) or {}
    url = outputs.get("web_url") or outputs.get("api_url")
    if ctx.simulated:
        await emit("warn", f"Simulated run: ZAP baseline against {url or 'the live URL'} skipped")
        return GateResult(True, "DAST skipped (simulated run)")
    if not url:
        return GateResult(False, f"No web_url or api_url in deploy/{env}/outputs.json to scan")
    if get_sandbox().mode != "docker" and not shutil.which("docker"):
        return GateResult(False, "DAST needs Docker to run OWASP ZAP (fails closed)")
    work = ctx.product_dir / analysis.SEC_DIR
    work.mkdir(parents=True, exist_ok=True)
    work.chmod(0o777)  # noqa: S103 - ZAP writes its report as its own user  # nosec B103
    target = _reachable_in_sandbox(url) if get_sandbox().mode == "docker" else url
    image = os.environ.get("SPECLOOM_ZAP_IMAGE", "ghcr.io/zaproxy/zaproxy:stable")
    await emit("info", f"$ zap-baseline {target}")
    code, out = await _docker("run", "--rm", "--add-host", "host.docker.internal:host-gateway",
                              "-v", f"{Sandbox.host_path(work)}:/zap/wrk:rw", image, "zap-baseline.py", "-t", target,
                              "-J", "zap.json", "-m", "3", "-I", timeout=1800)
    findings = analysis.parse_zap(work / "zap.json")
    if code not in (0, 1, 2) and not findings:
        return GateResult(False, f"ZAP did not run (exit {code}): {out[-400:]}")
    blockers = analysis.blocking(findings, str(cfg.get("fail_on", "high")))
    result = analysis.ToolResult("zap-baseline", "dast", "failed" if blockers else "passed", findings, blockers,
                                 output=f"{analysis.SEC_DIR}/zap.json")
    (work / f"dast-{env}.md").write_text(analysis.report_markdown([result], [], f"Dynamic scan · {env}"), "utf-8")
    await _commit_reports(ctx.product_dir, [f"{analysis.SEC_DIR}/**"], f"security: DAST report ({env})")
    if blockers:
        return GateResult(False, f"ZAP found {len(blockers)} alert(s) at or above "
                                 f"{cfg.get('fail_on', 'high')} on {url}:\n" + "\n".join(f"- {b.render()}" for b in blockers[:20]))
    return GateResult(True, f"ZAP baseline: no alerts at or above {cfg.get('fail_on', 'high')} ({len(findings)} lower)")


async def _source_scan(ctx: GateContext, emit: Emit) -> GateResult:
    """Door C baseline: report findings in the original source without failing (it is not ours yet)."""
    if ctx.source_dir is None:
        return GateResult(False, "No source folder")
    findings = await asyncio.to_thread(
        _scan, ctx.source_dir, ctx.guardrails.get("policy_rules", []), ctx.guardrails.get("policy_exclude", [])
    )
    report = ctx.product_dir / SPEC / "assessment" / "baseline-security.md"
    report.parent.mkdir(parents=True, exist_ok=True)
    body = "\n".join(f"- {f}" for f in findings) or "- No findings from built-in policy rules"
    report.write_text(f"# Baseline security findings (source app)\n\n{body}\n", encoding="utf-8")
    from .. import injection  # enterprise.md §1.6: what in this code tries to steer an AI agent?

    suspicious = await asyncio.to_thread(injection.scan, ctx.source_dir)
    (report.parent / "injection-scan.md").write_text(injection.report_markdown(suspicious, "the adopted source"),
                                                     encoding="utf-8")
    for item in suspicious[:10]:
        await emit("warn", f"Possible prompt injection: {item.render()}")
    await workspace.commit_paths(ctx.product_dir, [f"{SPEC}/assessment/**"], "spec: baseline security assessment")
    await emit("info" if not findings else "warn", f"Baseline: {len(findings)} finding(s) recorded")
    return GateResult(True, f"Baseline recorded ({len(findings)} policy finding(s), {len(suspicious)} possible "
                            "prompt-injection passage(s) for the gap-plan reviewer)")


async def _smoke(ctx: GateContext, emit: Emit) -> GateResult:
    compose = ctx.product_dir / "docker-compose.yml"
    if not compose.exists():
        return GateResult(False, "docker-compose.yml missing (fails closed)")
    if ctx.simulated or not shutil.which("docker"):
        await emit("warn", "Compose file present; container start skipped (simulated or no Docker)")
        return GateResult(True, "Compose file present")
    code, out = await _sh("docker compose config -q", ctx.product_dir)
    if code != 0:
        return GateResult(False, f"docker compose config failed: {out[-400:]}")
    return GateResult(True, "Compose configuration valid")


async def _merge(ctx: GateContext, emit: Emit) -> GateResult:
    if ctx.run_results.get("g.tests") != "passed":
        return GateResult(False, "Refusing to merge: full test suite has not passed")
    if not ctx.branch:
        return GateResult(False, "No change branch")
    branch = ctx.branch

    def do_merge() -> None:
        workspace.git(ctx.product_dir, "checkout", "main")
        workspace.git(ctx.product_dir, "merge", "--no-ff", branch, "-m", f"merge: {branch}")
    await asyncio.to_thread(do_merge)
    await emit("info", f"Merged {ctx.branch} into main")
    return GateResult(True, f"Merged {ctx.branch}")


async def _certify(ctx: GateContext, emit: Emit) -> GateResult:
    checks = {
        "Specification (docs/spec/prd.md)": _non_empty(ctx.product_dir / SPEC / "prd.md"),
        "API contract frozen": _non_empty(ctx.product_dir / SPEC / "contracts" / "VERSION"),
        "Characterization tests": any((ctx.product_dir / "tests" / "characterization").glob("*")),
        "CI pipeline": (ctx.product_dir / ".github").exists(),
        "Local deploy (docker-compose.yml)": (ctx.product_dir / "docker-compose.yml").exists(),
        "Test suite passed": ctx.run_results.get("g.tests") == "passed",
        "Security scan passed": ctx.run_results.get("g.security") == "passed",
    }
    score = round(100 * sum(checks.values()) / len(checks))
    lines = "\n".join(f"| {name} | {'✅' if ok else '❌'} |" for name, ok in checks.items())
    report = ctx.product_dir / SPEC / "compliance-report.md"
    report.write_text(
        f"# Compliance report\n\nScore: **{score}/100** against Org Profile `{ctx.org.get('id')}`\n\n"
        f"| Check | Result |\n|---|---|\n{lines}\n",
        encoding="utf-8",
    )
    await workspace.commit_paths(ctx.product_dir, [f"{SPEC}/compliance-report.md"], "spec: compliance report")
    threshold = 70
    if ctx.simulated:
        with report.open("a", encoding="utf-8") as fh:
            fh.write("\n> Simulated run: tests were not executed, so this score is illustrative only.\n")
        await emit("warn", f"Compliance score {score}/100 is illustrative (simulated run, tests not executed)")
        return GateResult(True, f"Compliance score {score}/100 (simulated, illustrative)")
    await emit("info", f"Compliance score {score}/100 (threshold {threshold})")
    return GateResult(score >= threshold, f"Compliance score {score}/100")


async def _refresh_practices(ctx: GateContext, emit: Emit) -> None:
    """After release, gate-backed practice rules (DAST, live checks, infra verify) have results: update the score."""
    from .. import practices

    old = await asyncio.to_thread(practices.read_report, ctx.product_dir)
    if old is None:
        return
    lanes = list((ctx.stack.get("lanes") or {}).keys())
    scope = practices.scope_for(ctx.params.get("intake") or {}, ctx.stack, lanes, org=ctx.org)
    new = await practices.evaluate(ctx.product_dir, scope, ctx.org, run=None, gate_results=ctx.run_results)
    before = {(r["pack"], r["rule"]): r for r in old["results"]}
    merged = [before.get((r["pack"], r["rule"]), r) if r["status"] == "not_run" else r for r in new["results"]]
    report = practices.score(merged)
    await asyncio.to_thread(practices.write_report, ctx.product_dir, report)
    await emit("info", f"Practice conformance after release: {report['score']}/100")


async def _finalize(ctx: GateContext, emit: Emit) -> GateResult:
    from .. import governance

    try:
        await _refresh_practices(ctx, emit)
    except Exception as exc:  # the score refresh never blocks finalising  # noqa: BLE001
        await emit("warn", f"Could not refresh the practice score: {exc}")

    version_file = ctx.product_dir / SPEC / "VERSION"
    current = version_file.read_text("utf-8").strip() if version_file.exists() else "0.0.0"
    if ctx.params.get("bump"):
        major, minor, patch = (int(x) for x in (current.split(".") + ["0", "0"])[:3])
        new = f"{major}.{minor + 1}.0" if (major, minor) != (0, 0) else "1.0.0"
    else:
        new = ctx.params.get("version", current)
    cr = ctx.params.get("cr")
    drift = await asyncio.to_thread(governance.baseline_drift, ctx.product_dir)
    if ctx.params.get("bump"):  # a change request: re-baseline what the CR changed (governance.md §1.5)
        files = governance.baseline_files(ctx.org)
        await asyncio.to_thread(governance.write_baseline, ctx.product_dir, new, files, cr, drift)
        governance.append(ctx.product_dir, "baseline", f"Requirements baseline v{new}" + (f" ({cr})" if cr else ""),
                          ref=f"BL-{new}", run_id=ctx.run_id, detail={"change_request": cr, "changed": drift})
    elif drift:
        return GateResult(False, "Requirements changed after the baseline without a change request: "
                                 + ", ".join(drift) + ". Raise a change request instead.")
    version_file.parent.mkdir(parents=True, exist_ok=True)
    version_file.write_text(new + "\n", encoding="utf-8")
    urls = {}
    for out in sorted((ctx.product_dir / "deploy").glob("*/outputs.json")):
        data = read_outputs(ctx.product_dir, out.parent.name) or {}
        urls[out.parent.name] = {k: data.get(k) for k in ("web_url", "api_url", "release") if data.get(k)}
    governance.append(ctx.product_dir, "release", f"Release v{new}" + (f" for {cr}" if cr else ""),
                      ref=f"REL-{new}", status="released", run_id=ctx.run_id,
                      detail={"version": new, "environments": urls, "change_request": cr})
    if cloud := ctx.params.get("replatform"):  # portability.md §4.7: the deferred cloud decision is now taken
        governance.append(ctx.product_dir, "decision", f"Cloud decision: {ctx.params.get('replatform_name', cloud)}",
                          status="decided", run_id=ctx.run_id,
                          detail={"cloud_decision": "decided", "cloud": cloud, "change_request": cr})
    if cr:
        governance.cr_status(ctx.product_dir, cr, "delivered", run_id=ctx.run_id, note=f"released in v{new}")
    await asyncio.to_thread(governance.export_to_product, ctx.product_dir, ctx.run_id)
    await workspace.commit_paths(ctx.product_dir, ["**"], f"release: spec v{new}")
    await asyncio.to_thread(workspace.git, ctx.product_dir, "tag", "-f", f"v{new}")
    await emit("info", f"Product at spec v{new}, tagged v{new}; ledger and lessons learnt written to docs/governance/")
    return GateResult(True, f"Released spec v{new}")


async def _portability(ctx: GateContext, emit: Emit) -> GateResult:
    """Cloud decided later: cloud SDKs only inside adapter paths (portability.md §2.3)."""
    from .. import portability

    findings = await asyncio.to_thread(portability.scan, ctx.product_dir)
    if findings:
        return GateResult(False, "Cloud-specific code outside adapters (move it behind the interface in an "
                                 "adapters/ folder):\n" + "\n".join(f"- {f}" for f in findings[:40]))
    await emit("info", "No cloud-specific code outside adapters")
    return GateResult(True, "Portable: cloud code only in adapters and infra/")


async def _requirements_baseline(ctx: GateContext, emit: Emit) -> GateResult:
    """Freeze the approved requirements (governance.md §1): later changes must come as change requests."""
    from .. import governance

    files = [f for f in ctx.params.get("files", governance.DEFAULT_BASELINE) if _non_empty(ctx.product_dir / f)]
    if not files:
        return GateResult(False, "Nothing to baseline: no approved requirement files found")
    version = str(ctx.params.get("version", "1.0"))
    await asyncio.to_thread(governance.write_baseline, ctx.product_dir, version, files)
    await workspace.commit_paths(ctx.product_dir, [governance.BASELINE_FILE], f"spec: requirements baseline v{version}")
    governance.append(ctx.product_dir, "baseline", f"Requirements baseline v{version}", ref=f"BL-{version}",
                      run_id=ctx.run_id, detail={"files": files})
    await emit("info", f"Requirements baselined (v{version}, {len(files)} files). From now on changes go as change "
                       "requests.")
    return GateResult(True, f"Requirements baseline v{version}: {len(files)} files fixed")


async def _baseline_intact(ctx: GateContext, emit: Emit) -> GateResult:
    from .. import governance

    base = await asyncio.to_thread(governance.read_baseline, ctx.product_dir)
    if base is None:
        await emit("warn", "This product has no requirements baseline yet; this change request will create one")
        return GateResult(True, "No baseline yet (created when this change is released)")
    drift = await asyncio.to_thread(governance.baseline_drift, ctx.product_dir)
    if drift:
        return GateResult(False, f"Baselined requirements were edited outside a change request: {', '.join(drift)}. "
                                 "Revert them, or describe the edit in this change request and restore the files.")
    return GateResult(True, f"Requirements match baseline v{base.get('version')}")


async def _review_verdict(ctx: GateContext, emit: Emit) -> GateResult:
    reviews = sorted((ctx.product_dir / SPEC / "reviews").glob("*.md"))
    if not reviews:
        return GateResult(False, "No code review files in docs/spec/reviews/ (fails closed)")
    blocking = []
    for path in reviews:
        text = path.read_text("utf-8", errors="replace")
        verdicts = re.findall(r"^\s*\**verdict\**\s*:\s*\**\s*(approved|changes requested)", text, re.I | re.M)
        if not verdicts or verdicts[-1].lower() != "approved":
            blocking.append(f"## {path.name}\n{text[-2500:]}")
    if blocking:
        return GateResult(False, "Code review requested changes:\n" + "\n\n".join(blocking))
    await emit("info", f"{len(reviews)} review(s) approved")
    return GateResult(True, f"{len(reviews)} review(s) approved")


async def _perf(ctx: GateContext, emit: Emit) -> GateResult:
    folder = ctx.product_dir / "tests" / "perf"
    files = [p for p in folder.rglob("*") if p.is_file()] if folder.exists() else []
    if not files:
        return GateResult(False, "No performance tests in tests/perf/ (fails closed)")
    if ctx.simulated:
        await emit("warn", "Simulated run: performance scripts present, thresholds not executed")
        return GateResult(True, "Skipped (simulated run)")
    scripts = [p for p in files if p.suffix in (".js", ".ts")]
    missing = [p.name for p in scripts if "thresholds" not in p.read_text("utf-8", errors="ignore")]
    if not scripts or missing:
        return GateResult(False, f"k6 scripts must define thresholds (smoke, scalability, latency). Missing in: "
                                 f"{', '.join(missing) or 'no .js scripts found'}")
    from ..sandbox import get_sandbox

    if get_sandbox().mode != "docker" and not shutil.which("k6"):
        return GateResult(False, "k6 is not installed on the worker (fails closed); use SPECLOOM_SANDBOX=docker")
    urls = output_urls(read_outputs(ctx.product_dir, _env(ctx)) or {})
    base = urls.get("api_url") or urls.get("web_url")
    if not base:
        return GateResult(False, "No live URL in deploy/outputs.json to test against")
    for script in scripts:
        rel = script.relative_to(ctx.product_dir)
        await emit("info", f"$ k6 run {rel} against {base}")
        code, out = await _sh(f"k6 run --quiet -e BASE_URL={_reachable_in_sandbox(base)} {rel}", ctx.product_dir, timeout=1800)
        for line in out.splitlines()[-12:]:
            await emit("debug", line)
        if code != 0:
            hint = "thresholds crossed" if code == 99 else f"exit {code}"
            return GateResult(False, f"{rel} failed against the live URL ({hint}):\n{out[-2500:]}")
    return GateResult(True, f"{len(scripts)} k6 script(s) passed their thresholds against {base}")


# ---------------------------------------------------------------- guidelines, infra policy, deployment


GUARDRAIL_KEYS = ["allowed_regions", "allowed_services", "forbidden_services", "required_tags", "security_controls"]


def load_guardrails_yaml(product_dir: Path) -> dict[str, Any] | None:
    path = product_dir / SPEC / "guardrails.yaml"
    if not path.is_file():
        return None
    data = yaml.safe_load(path.read_text("utf-8")) or {}
    return data if isinstance(data, dict) else None


async def _guidelines_checklist(ctx: GateContext, emit: Emit) -> GateResult:
    try:
        data = load_guardrails_yaml(ctx.product_dir)
    except yaml.YAMLError as exc:
        return GateResult(False, f"docs/spec/guardrails.yaml is not valid YAML: {exc}")
    if data is None:
        return GateResult(False, "docs/spec/guardrails.yaml is missing")
    problems = [f"`{k}` must be a list" for k in GUARDRAIL_KEYS if not isinstance(data.get(k), list)]
    if problems:
        return GateResult(False, "guardrails.yaml is incomplete:\n" + "\n".join(f"- {p}" for p in problems))
    if not data.get("security_controls"):
        return GateResult(False, "guardrails.yaml lists no security_controls; every guideline set has at least one")
    await emit("info", f"Your guidelines: {len(data['allowed_regions'])} region(s), {len(data['allowed_services'])} "
                       f"allowed service(s), {len(data['security_controls'])} security control(s)")
    return GateResult(True, "Guidelines converted to an enforceable checklist")


_REGION_RE = re.compile(r"""\b(?:location|region)\s*[:=]\s*["']([a-z0-9-]+)["']""", re.I)


def _effective_rules(ctx: GateContext) -> dict[str, list[str]]:
    data = load_guardrails_yaml(ctx.product_dir) or {}
    cloud = ctx.guardrails.get("cloud", {})
    return {
        "allowed_regions": [r.lower() for r in (data.get("allowed_regions") or cloud.get("allowed_regions") or [])],
        "forbidden_services": [s.lower() for s in (data.get("forbidden_services") or cloud.get("forbidden_services") or [])],
        "required_tags": data.get("required_tags") or cloud.get("tags_required") or [],
    }


async def _infra_policy(ctx: GateContext, emit: Emit) -> GateResult:
    rules = _effective_rules(ctx)
    files = [p for p in (ctx.product_dir / "infra").rglob("*") if p.is_file()] if (ctx.product_dir / "infra").exists() else []
    iac = [p for p in files if p.suffix in (".tf", ".tofu", ".bicep", ".json", ".yaml", ".yml", ".hcl")]
    problems: list[str] = []
    for path in iac:
        rel = str(path.relative_to(ctx.product_dir))
        text = path.read_text("utf-8", errors="ignore")
        low = text.lower()
        if rules["allowed_regions"]:
            for region in _REGION_RE.findall(text):
                if region.lower() not in rules["allowed_regions"]:
                    problems.append(f"{rel}: region `{region}` is not allowed (allowed: {', '.join(rules['allowed_regions'])})")
        for svc in rules["forbidden_services"]:
            if svc and svc.replace("-", "_") in low.replace("-", "_"):
                problems.append(f"{rel}: uses forbidden service `{svc}`")
    if iac and rules["required_tags"]:
        corpus = "\n".join(p.read_text("utf-8", errors="ignore") for p in iac).lower()
        missing = [t for t in rules["required_tags"] if str(t).lower() not in corpus]
        if missing:
            problems.append(f"required tags never set in infra code: {', '.join(missing)}")
    if iac and not ctx.simulated:
        from ..sandbox import get_sandbox

        if get_sandbox().mode != "docker" and not shutil.which("checkov"):
            problems.append("checkov is not available on the worker (fails closed); use SPECLOOM_SANDBOX=docker")
        else:
            code, out = await _sh("checkov -d infra --quiet --compact --framework terraform,cloudformation,bicep,"
                                  "kubernetes,dockerfile -o cli", ctx.product_dir, label="checkov")
            if code != 0:
                problems.append("Checkov policy failures:\n" + "\n".join(out.splitlines()[-40:]))
    if problems:
        return GateResult(False, "Infra code breaks your guidelines:\n" + "\n".join(f"- {p}" for p in problems[:30]))
    await emit("info", f"{len(iac)} infra file(s) checked against regions, forbidden services and required tags")
    return GateResult(True, f"Infra code obeys the guidelines ({len(iac)} file(s) checked)")


def read_outputs(product_dir: Path, environment: str | None = None) -> dict[str, Any] | None:
    path = product_dir / "deploy" / environment / "outputs.json" if environment else product_dir / "deploy" / "outputs.json"
    if not path.is_file():
        return None
    try:
        data = json.loads(path.read_text("utf-8"))
    except json.JSONDecodeError:
        return None
    return data if isinstance(data, dict) else None


def output_urls(outputs: dict[str, Any]) -> dict[str, str]:
    return {k: v for k, v in outputs.items() if k.endswith("_url") and isinstance(v, str) and v.startswith("http")}


def _env(ctx: GateContext) -> str | None:
    return ctx.params.get("environment")


def _outputs_name(ctx: GateContext) -> str:
    return f"deploy/{_env(ctx)}/outputs.json" if _env(ctx) else "deploy/outputs.json"


async def _infra_verify(ctx: GateContext, emit: Emit) -> GateResult:
    outputs = read_outputs(ctx.product_dir, _env(ctx))
    if outputs is None:
        return GateResult(False, f"{_outputs_name(ctx)} is missing or not valid JSON")
    if ctx.simulated:
        await emit("warn", "Simulated run: cloud resources not queried")
        return GateResult(True, "Skipped (simulated run)")
    from .. import packs

    cloud = packs.get_cloud(ctx.params.get("cloud", "local"))
    cmd = (cloud.get("verify") or "").replace("{slug}", ctx.params.get("slug") or ctx.product_dir.name).replace(
        "{env}", _env(ctx) or "")
    if not cmd:
        return GateResult(True, "No verification command for this target")
    from ..sandbox import get_sandbox

    cli = cmd.split()[0]
    if get_sandbox().mode != "docker" and not shutil.which(cli):
        return GateResult(False, f"`{cli}` CLI is not installed on the worker (fails closed)")
    from ..sandbox import deploy_env

    code, out = await _sh(cmd, ctx.product_dir, timeout=300, env_names=deploy_env(cloud), label="infra-verify",
                          docker=bool(cloud.get("docker_access")), tenant=ctx.tenant)
    value = out.strip().splitlines()[-1].strip() if out.strip() else ""
    if code != 0 or not value or value in ("0", "[]"):
        return GateResult(False, f"No resources found in {cloud['name']} (`{cmd}` → exit {code}):\n{out[-1500:]}")
    await emit("info", f"{cloud['name']} resources confirmed: {value[:200]}")
    return GateResult(True, f"Resources exist in {cloud['name']}")


def _reachable(url: str) -> str:
    """From the worker: 'localhost' products run on the host, or inside the isolated sandbox engine (compose)."""
    alias = os.environ.get("SPECLOOM_LOCAL_HOST_ALIAS") or ("host.docker.internal" if os.environ.get("SPECLOOM_IN_DOCKER")
                                                            else "")
    if alias and urlparse(url).hostname in ("localhost", "127.0.0.1"):
        return url.replace(urlparse(url).hostname or "localhost", alias, 1)
    return url


def _reachable_in_sandbox(url: str) -> str:
    """From inside a sandbox container, the machine (or engine) running the product is host.docker.internal."""
    from ..sandbox import get_sandbox

    if get_sandbox().mode == "docker" and urlparse(url).hostname in ("localhost", "127.0.0.1"):
        return url.replace(urlparse(url).hostname or "localhost", "host.docker.internal", 1)
    return url


async def check_urls(urls: dict[str, str], emit: Emit, wait_s: int) -> list[str]:
    problems: list[str] = []
    async with httpx.AsyncClient(timeout=15, follow_redirects=True, verify=True) as client:
        for name, url in urls.items():
            deadline = time.monotonic() + wait_s
            last = ""
            while True:
                try:
                    resp = await client.get(_reachable(url))
                    if resp.status_code < 400:
                        await emit("info", f"{name} {url} → HTTP {resp.status_code}")
                        break
                    last = f"HTTP {resp.status_code}"
                except httpx.HTTPError as exc:
                    last = type(exc).__name__
                if time.monotonic() > deadline:
                    problems.append(f"{name} {url} did not answer successfully within {wait_s}s (last: {last})")
                    break
                await asyncio.sleep(5)
    return problems


async def _live_health(ctx: GateContext, emit: Emit) -> GateResult:
    outputs = read_outputs(ctx.product_dir, _env(ctx))
    if outputs is None:
        return GateResult(False, f"{_outputs_name(ctx)} is missing or not valid JSON")
    urls = output_urls(outputs)
    if not urls:
        return GateResult(False, f"{_outputs_name(ctx)} has no web_url or api_url")
    if ctx.simulated:
        await emit("warn", f"Simulated run: {len(urls)} URL(s) recorded, not called")
        return GateResult(True, "Skipped (simulated run)")
    problems = await check_urls(urls, emit, int(os.environ.get("SPECLOOM_LIVE_WAIT_S", "300")))
    if problems:
        return GateResult(False, "Deployment is not live:\n" + "\n".join(f"- {p}" for p in problems))
    return GateResult(True, f"{len(urls)} live URL(s) answering")


async def _traceability(ctx: GateContext, emit: Emit) -> GateResult:
    """Every user story id in the PRD appears in at least one end-to-end test (enterprise.md §4)."""
    prd = ctx.product_dir / SPEC / "prd.md"
    if not prd.is_file():
        return GateResult(False, "docs/spec/prd.md is missing")
    stories = sorted(set(re.findall(r"\bUS-\d{2,3}\b", prd.read_text("utf-8", errors="replace"))))
    if not stories:
        return GateResult(False, "The PRD has no user story ids (US-01, …) to trace")
    folder = ctx.product_dir / "tests" / "e2e"
    corpus = "\n".join(p.read_text("utf-8", errors="ignore") for p in folder.rglob("*") if p.is_file()) \
        if folder.exists() else ""
    missing = [s for s in stories if s not in corpus]
    if missing:
        return GateResult(False, "These user stories have no end-to-end test that mentions their id: "
                                 + ", ".join(missing) + ". Reference the story id in each test name or comment.")
    await emit("info", f"All {len(stories)} user stories are covered by end-to-end tests")
    return GateResult(True, f"{len(stories)}/{len(stories)} stories traced to end-to-end tests")


async def _contract_test(ctx: GateContext, emit: Emit) -> GateResult:
    """The deployed API must behave as the frozen OpenAPI contract says (Schemathesis)."""
    contract = ctx.product_dir / SPEC / "contracts" / "openapi.yaml"
    if not contract.is_file():
        return GateResult(False, "Frozen contract docs/spec/contracts/openapi.yaml is missing")
    if ctx.simulated:
        await emit("warn", "Simulated run: contract tests not executed against a live API")
        return GateResult(True, "Skipped (simulated run)")
    urls = output_urls(read_outputs(ctx.product_dir, _env(ctx)) or {})
    base = urls.get("api_url") or urls.get("web_url")
    if not base:
        return GateResult(False, "No API URL to test the contract against")
    root = base.split("/api/health")[0].split("/health")[0]
    from ..sandbox import get_sandbox

    if get_sandbox().mode != "docker" and not shutil.which("schemathesis"):
        return GateResult(False, "schemathesis is not available on the worker (fails closed)")
    code, out = await _sh(f"schemathesis run {SPEC}/contracts/openapi.yaml --url {_reachable_in_sandbox(root)} "
                          "--checks all --max-examples 25", ctx.product_dir, timeout=1800, label="contract")
    if code != 0:
        return GateResult(False, "The live API does not match the frozen contract:\n" + "\n".join(out.splitlines()[-40:]))
    return GateResult(True, "Live API matches the frozen OpenAPI contract")


async def _infra_gone(ctx: GateContext, emit: Emit) -> GateResult:
    if ctx.simulated:
        await emit("warn", "Simulated run: cloud not queried")
        return GateResult(True, "Skipped (simulated run)")
    from .. import packs
    from ..sandbox import deploy_env

    cloud = packs.get_cloud(ctx.params.get("cloud", "local"))
    cmd = (cloud.get("verify") or "").replace("{slug}", ctx.params.get("slug") or ctx.product_dir.name)
    if not cmd:
        return GateResult(True, "No verification command for this target")
    code, out = await _sh(cmd, ctx.product_dir, timeout=300, env_names=deploy_env(cloud), label="infra-gone",
                          docker=bool(cloud.get("docker_access")), tenant=ctx.tenant)
    value = out.strip().splitlines()[-1].strip() if out.strip() else ""
    if code == 0 and value not in ("", "0", "[]"):
        return GateResult(False, f"Resources still exist after destroy: {value[:500]}")
    return GateResult(True, f"No tagged resources left in {cloud['name']}")


def _non_empty(path: Path) -> bool:
    if path.is_dir():
        return any(path.iterdir())
    return path.is_file() and path.stat().st_size > 0


async def _sh(cmd: str, cwd: Path, timeout: int = 1800, env_names: list[str] | None = None,
              label: str = "gate", docker: bool = False, tenant: str = "default") -> tuple[int, str]:
    """Every gate command runs in the task sandbox with only the env it needs (none by default)."""
    from ..sandbox import docker_access, get_sandbox

    return await get_sandbox().run(cmd, cwd, env_names=env_names or [], timeout=timeout, label=label,
                                   docker=docker_access() if docker else None, tenant=tenant)


async def _goal_coverage(ctx: GateContext, emit: Emit) -> GateResult:
    from .integrity import goal_coverage

    ok, summary = await asyncio.to_thread(goal_coverage, ctx.product_dir, ctx.run_id)
    await emit("info" if ok else "error", summary)
    return GateResult(ok, summary)


async def _test_integrity(ctx: GateContext, emit: Emit) -> GateResult:
    from .integrity import run_base, test_integrity

    base = await asyncio.to_thread(run_base, ctx.run_id)
    if not base:
        return GateResult(True, "No starting commit recorded for this run: nothing to compare against")
    ok, problems = await asyncio.to_thread(test_integrity, ctx.product_dir, base, ctx.branch or "HEAD",
                                           ctx.params.get("allowed_deletions", []))
    for p in problems[:20]:
        await emit("error", p)
    if ok:
        return GateResult(True, f"Tests intact since {base[:10]}: none deleted or skipped, coverage not lower")
    return GateResult(False, "Tests were weakened instead of the code being fixed:\n" +
                      "\n".join(f"- {p}" for p in problems[:30]) +
                      "\nRestore the tests and fix the code. A deliberate removal needs a CR.")


async def _anti_regression(ctx: GateContext, emit: Emit) -> GateResult:
    from .integrity import REGRESSION_FILE, load_checklist

    checks, errors = await asyncio.to_thread(load_checklist, ctx.product_dir)
    if errors:
        return GateResult(False, f"{REGRESSION_FILE}: " + "; ".join(errors))
    if not checks:
        return GateResult(True, f"No entries in {REGRESSION_FILE} yet")
    if ctx.simulated:
        return GateResult(True, f"{len(checks)} regression check(s) listed (not executed in a simulated run)")
    failed = []
    for item in checks:
        await emit("info", f"$ {item['id']}: {item['run']}")
        code, out = await _sh(str(item["run"]), ctx.product_dir, timeout=int(item.get("timeout", 600)),
                              label=f"regression {item['id']}", tenant=ctx.tenant)
        if code != 0:
            failed.append(f"{item['id']} ({item['why']}): exit {code}\n{out[-600:]}")
    if failed:
        return GateResult(False, "Known problems came back:\n" + "\n".join(f"- {f}" for f in failed))
    return GateResult(True, f"All {len(checks)} regression checks pass")


async def _ledger_lint(ctx: GateContext, emit: Emit) -> GateResult:
    from .integrity import ledger_lint

    problems = await asyncio.to_thread(ledger_lint, ctx.product_dir)
    if problems:
        return GateResult(False, "Ledger problems:\n" + "\n".join(f"- {p}" for p in problems[:30]))
    return GateResult(True, "Ledger is append-only, hash-chained and complete")


async def _delta_spec(ctx: GateContext, emit: Emit) -> GateResult:
    from .integrity import delta_spec

    rel = str(ctx.params.get("delta", ""))
    if ctx.simulated and not (ctx.product_dir / rel).exists():
        return GateResult(True, "Simulated run: delta spec format not checked")
    problems = await asyncio.to_thread(delta_spec, ctx.product_dir, rel)
    if problems:
        return GateResult(False, f"{rel}: " + "; ".join(problems))
    return GateResult(True, f"{rel} lists ADDED / MODIFIED / REMOVED against the baseline")


async def _impact_owners(ctx: GateContext, emit: Emit) -> GateResult:
    """CODEOWNERS: who must review the paths this change touches (written next to the impact analysis)."""
    from .. import repos

    rules = await asyncio.to_thread(repos.codeowners, ctx.product_dir)
    impact = ctx.product_dir / str(ctx.params.get("impact", ""))
    if not rules:
        return GateResult(True, "No CODEOWNERS file: no extra reviewers required")
    text = impact.read_text("utf-8", errors="replace") if impact.is_file() else ""
    paths = sorted(set(re.findall(r"`?([\w./-]+/[\w.-]+\.[a-zA-Z0-9]+)`?", text)))
    owners = repos.owners_for(rules, paths)
    out = ctx.product_dir / str(ctx.params.get("out", "docs/spec/changes/owners.md"))
    out.parent.mkdir(parents=True, exist_ok=True)
    lines = ["# Code owners for this change", "", "From CODEOWNERS (last matching rule wins). These people review the "
             "pull request.", ""]
    lines += [f"- **{o}**: " + ", ".join(f"`{p}`" for p in ps[:12]) for o, ps in sorted(owners.items())]
    out.write_text("\n".join(lines or ["- none"]) + "\n", encoding="utf-8")
    await _commit_reports(ctx.product_dir, [str(ctx.params.get("out"))], "governance: code owners for the change")
    if not paths:
        return GateResult(True, "The impact analysis lists no file paths; owners could not be derived")
    return GateResult(True, f"{len(paths)} impacted path(s); reviewers: {', '.join(sorted(owners)) or 'none matched'}")


async def _pull_request(ctx: GateContext, emit: Emit) -> GateResult:
    """Hand the change over as a pull request on the repository's own host (GitHub, GitLab, Azure Repos)."""
    from .. import githost

    title = str(ctx.params.get("pr_title") or "SpecLoom change")
    spec = ctx.product_dir / SPEC
    parts = [f"Delivered by SpecLoom ({ctx.params.get('cr', '')}).", ""]
    for name in ("changes", "reviews"):
        folder = spec / name
        for f in sorted(folder.glob("*.md"))[:6] if folder.exists() else []:
            parts.append(f"- `{f.relative_to(ctx.product_dir).as_posix()}`")
    parts += ["", "Gates passed: tests, security scan, test integrity, anti-regression. Evidence is in docs/spec/ and "
              "docs/security/ on this branch."]
    body = "\n".join(parts)
    note = ctx.product_dir / "docs" / "governance" / "pull-request.md"
    note.parent.mkdir(parents=True, exist_ok=True)
    remote = await asyncio.to_thread(githost.origin, ctx.product_dir)
    if ctx.simulated or remote is None:
        note.write_text(f"# {title}\n\n{body}\n\nBranch: `{ctx.branch}`\n", encoding="utf-8")
        await _commit_reports(ctx.product_dir, ["docs/governance/pull-request.md"], "governance: pull request text")
        why = "simulated run" if ctx.simulated else "no https/ssh origin remote"
        return GateResult(True, f"Pull request prepared in docs/governance/pull-request.md ({why}; not pushed)")
    if not ctx.branch:
        return GateResult(False, "No work branch to open a pull request from")
    base = await asyncio.to_thread(githost.default_branch, ctx.product_dir)
    try:
        url = await asyncio.to_thread(githost.open_pull_request, ctx.product_dir, remote, ctx.branch, base, title,
                                      body, ctx.tenant)
    except githost.HostError as exc:
        return GateResult(False, f"Could not open the pull request: {exc}")
    await emit("info", f"Pull request: {url}")
    return GateResult(True, f"Pull request opened: {url}")


async def _cross_contracts(ctx: GateContext, emit: Emit) -> GateResult:
    """Multi-repo programme: this repo's contract change must not break any consumer in other repos."""
    from .. import githost, programmes

    name = str(ctx.params.get("programme", ""))
    try:
        manifest = await asyncio.to_thread(programmes.load, name)
    except programmes.ProgrammeError as exc:
        return GateResult(False, str(exc))
    contracts = await asyncio.to_thread(programmes.contracts_on_disk, name)
    origin = await asyncio.to_thread(githost.origin, ctx.product_dir)
    me = next((r for r in manifest.get("repos") or [] if origin and r["url"].rstrip("/").removesuffix(".git") ==
               origin.rstrip("/").removesuffix(".git")), None)
    if me and me.get("contract") and (ctx.product_dir / me["contract"]).is_file():
        contracts[me["name"]] = (ctx.product_dir / me["contract"]).read_text("utf-8", errors="replace")
    problems = programmes.check(manifest, contracts)
    if problems:
        return GateResult(False, "This change breaks other repositories in the programme:\n"
                          + "\n".join(f"- {p}" for p in problems[:30]))
    return GateResult(True, f"All cross-repo contracts in programme '{name}' still hold")


async def _eol(ctx: GateContext, emit: Emit) -> GateResult:
    from .. import eol

    found = await asyncio.to_thread(eol.detect, ctx.product_dir)
    problems = eol.check(found) + eol.check_stack(ctx.stack)
    for item in found[:30]:
        await emit("debug", f"{item['product']} {item['cycle']} ({item['file']})")
    if problems:
        for p in problems:
            await emit("error", f"{p['file']}: {p['problem']}")
        return GateResult(False, "Past end of life (support, security fixes and patches have stopped):\n" +
                          "\n".join(f"- {p['file']}: {p['problem']}" for p in problems[:20]))
    data = eol.data()
    return GateResult(True, f"{len(found)} version declaration(s) checked; none past end of life "
                            f"(end-of-life data {data['checked']}, {data['source'] or 'endoflife.date'})")


async def _practices(ctx: GateContext, emit: Emit) -> GateResult:
    """Every applicable practice rule is checked; a failed required rule fails the gate (fix loop)."""
    from .. import practices

    lanes = list((ctx.stack.get("lanes") or {}).keys())
    scope = practices.scope_for(ctx.params.get("intake") or {}, ctx.stack, ctx.params.get("lanes") or lanes,
                                org=ctx.org)

    async def run(cmd: str) -> tuple[int, str]:
        await emit("info", f"$ {cmd}")
        return await _sh(cmd, ctx.product_dir, timeout=900, label="practices", tenant=ctx.tenant)

    report = await practices.evaluate(ctx.product_dir, scope, ctx.org, run=None if ctx.simulated else run,
                                      gate_results=ctx.run_results)
    await asyncio.to_thread(practices.write_report, ctx.product_dir, report)
    await _commit_reports(ctx.product_dir, [practices.REPORT_MD, practices.REPORT_JSON],
                          "docs: practice conformance report")
    failed = report["required_failed"]
    head = f"Practice conformance {report['score']}/100 ({report['counts']['passed']} passed, " \
           f"{report['counts']['failed']} failed, {report['counts']['not_run']} not run)"
    if ctx.simulated:
        return GateResult(True, head + " — simulated run: reported, not enforced")
    if failed:
        return GateResult(False, head + ". Required rules failing:\n" +
                          "\n".join(f"- {r['rule']} {r['title']}: {r['detail']}" for r in failed[:25]))
    return GateResult(True, head + ". All required rules pass. Report: docs/quality/practices.md")


async def _reference_capture(ctx: GateContext, emit: Emit) -> GateResult:
    """Study step: record what a visitor can see of the reference (clean room), at three widths."""
    from .. import reference

    urls = list(ctx.params.get("urls") or [])
    images = None
    if ctx.params.get("images"):
        from ..config import get_settings

        root = get_settings().sources_root
        if root is not None:
            candidate = Path(os.path.realpath(os.path.join(str(root), str(ctx.params["images"]))))
            if str(candidate).startswith(os.path.realpath(str(root)) + os.sep) and candidate.is_dir():
                images = candidate
    for url in urls:
        await emit("info", f"Studying {url} at 390, 768 and 1366 px (what a visitor can see)")
    try:
        data = await reference.study(ctx.product_dir, urls, images)
    except reference.BlockedTarget as exc:
        return GateResult(False, f"Reference refused: {exc}")
    except Exception as exc:  # noqa: BLE001 - a browser that cannot start must explain itself
        return GateResult(False, f"Could not study the reference: {exc}. Install a Chromium/Chrome browser on the "
                                 "worker (or set SPECLOOM_CHROME) and the 'reference' extra: pip install "
                                 "'spec-loom[reference]'")
    await _commit_reports(ctx.product_dir, [f"{reference.CAPTURE_DIR}/**"], "docs: reference study (clean room)")
    pages, shots = len(data["pages"]), sum(len(p["shots"]) for p in data["pages"])
    if not pages and not data["uploaded"]:
        return GateResult(False, "Nothing was captured from the reference")
    return GateResult(True, f"Studied {pages} screen(s), {shots} screenshot(s)"
                            f"{', plus ' + str(len(data['uploaded'])) + ' uploaded' if data['uploaded'] else ''}. "
                            f"Brief: {reference.CAPTURE_DIR}/summary.md")


async def _visual_check(ctx: GateContext, emit: Emit) -> GateResult:
    """Compare the running build with the reference: structure (headings, navigation, actions, fields) and looks."""
    from .. import reference

    env = ctx.params.get("environment", "dev")
    outputs = read_outputs(ctx.product_dir, env) or {}
    url = outputs.get("web_url")
    if ctx.simulated:
        return GateResult(True, "Visual check skipped (simulated run: nothing is running)")
    if not url:
        return GateResult(False, f"No web_url in deploy/{env}/outputs.json to compare with the reference")
    await emit("info", f"Comparing {url} with the reference at 390, 768 and 1366 px")
    try:
        result = await reference.check(ctx.product_dir, url)
    except Exception as exc:  # noqa: BLE001
        return GateResult(False, f"Visual check could not run: {exc}")
    await _commit_reports(ctx.product_dir, [reference.REPORT_MD, reference.REPORT_JSON, "docs/quality/visual-check/**"],
                          f"quality: visual check against the reference ({env})")
    head = f"Matches the reference {round(result['score'] * 100)}% (pass mark {round(result['threshold'] * 100)}%)"
    gaps = [f"- `{p['path']}`: {m}" for p in result["pages"] for m in p["missing"]][:25]
    if result["passed"]:
        return GateResult(True, head + ". Report: " + reference.REPORT_MD)
    if not ctx.params.get("enforce", True):
        return GateResult(True, head + " — report only (reference_check=report):\n" + "\n".join(gaps))
    return GateResult(False, head + ". What doesn't match yet:\n" + "\n".join(gaps))


_GATES = {
    "reference_capture": _reference_capture,
    "visual_check": _visual_check,
    "eol": _eol,
    "practices": _practices,
    "spec_consistency": _spec_consistency,
    "contract_freeze": _contract_freeze,
    "test_suite": _test_suite,
    "security_scan": _security_scan,
    "source_scan": _source_scan,
    "smoke": _smoke,
    "merge": _merge,
    "certify": _certify,
    "review_verdict": _review_verdict,
    "guidelines_checklist": _guidelines_checklist,
    "infra_policy": _infra_policy,
    "infra_verify": _infra_verify,
    "live_health": _live_health,
    "traceability": _traceability,
    "contract_test": _contract_test,
    "infra_gone": _infra_gone,
    "perf": _perf,
    "finalize": _finalize,
    "requirements_baseline": _requirements_baseline,
    "baseline_intact": _baseline_intact,
    "portability": _portability,
    "dast": _dast,
    "goal_coverage": _goal_coverage,
    "test_integrity": _test_integrity,
    "anti_regression": _anti_regression,
    "ledger_lint": _ledger_lint,
    "delta_spec": _delta_spec,
    "impact_owners": _impact_owners,
    "pull_request": _pull_request,
    "cross_contracts": _cross_contracts,
}
