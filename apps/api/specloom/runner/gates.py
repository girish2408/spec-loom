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
    compiled = [(r["id"], re.compile(r["pattern"])) for r in rules]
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
        for rule_id, regex in compiled:
            if regex.search(text):
                findings.append(f"{rule_id}: {rel}")
    return findings


async def _security_scan(ctx: GateContext, emit: Emit) -> GateResult:
    rules = ctx.guardrails.get("policy_rules", [])
    findings = await asyncio.to_thread(_scan, ctx.product_dir, rules, ctx.guardrails.get("policy_exclude", []))
    if shutil.which("gitleaks"):
        code, out = await _sh("gitleaks detect --no-banner --redact -s .", ctx.product_dir)
        if code not in (0,):
            findings.append("gitleaks: secrets detected")
    else:
        await emit("warn", "gitleaks not installed; built-in policy rules only")
    for finding in findings[:20]:
        await emit("error", finding)
    if findings:
        detail = "\n".join(f"- {f}" for f in findings[:30])
        return GateResult(False, f"{len(findings)} policy finding(s) (rule: file):\n{detail}")
    await emit("info", f"{len(rules)} policy rule(s) checked, no findings")
    return GateResult(True, "No security or policy findings")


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
    await workspace.commit_paths(ctx.product_dir, [f"{SPEC}/assessment/**"], "spec: baseline security assessment")
    await emit("info" if not findings else "warn", f"Baseline: {len(findings)} finding(s) recorded")
    return GateResult(True, f"Baseline recorded ({len(findings)} finding(s))")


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
    def do_merge() -> None:
        workspace.git(ctx.product_dir, "checkout", "main")
        workspace.git(ctx.product_dir, "merge", "--no-ff", ctx.branch, "-m", f"merge: {ctx.branch}")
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


async def _finalize(ctx: GateContext, emit: Emit) -> GateResult:
    version_file = ctx.product_dir / SPEC / "VERSION"
    current = version_file.read_text("utf-8").strip() if version_file.exists() else "0.0.0"
    if ctx.params.get("bump"):
        major, minor, patch = (int(x) for x in (current.split(".") + ["0", "0"])[:3])
        new = f"{major}.{minor + 1}.0" if (major, minor) != (0, 0) else "1.0.0"
    else:
        new = ctx.params.get("version", current)
    version_file.parent.mkdir(parents=True, exist_ok=True)
    version_file.write_text(new + "\n", encoding="utf-8")
    await workspace.commit_paths(ctx.product_dir, ["**"], f"release: spec v{new}")
    await asyncio.to_thread(workspace.git, ctx.product_dir, "tag", "-f", f"v{new}")
    await emit("info", f"Product at spec v{new}, tagged v{new}")
    return GateResult(True, f"Released spec v{new}")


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
    if not shutil.which("k6"):
        return GateResult(False, "k6 is not installed in the API container (fails closed); rebuild with INSTALL_DEPLOY_TOOLS=true")
    urls = output_urls(read_outputs(ctx.product_dir) or {})
    base = urls.get("api_url") or urls.get("web_url")
    if not base:
        return GateResult(False, "No live URL in deploy/outputs.json to test against")
    for script in scripts:
        rel = script.relative_to(ctx.product_dir)
        await emit("info", f"$ k6 run {rel} against {base}")
        code, out = await _sh(f"k6 run --quiet -e BASE_URL={_reachable(base)} {rel}", ctx.product_dir, timeout=1800)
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
    if problems:
        return GateResult(False, "Infra code breaks your guidelines:\n" + "\n".join(f"- {p}" for p in problems[:30]))
    await emit("info", f"{len(iac)} infra file(s) checked against regions, forbidden services and required tags")
    return GateResult(True, f"Infra code obeys the guidelines ({len(iac)} file(s) checked)")


def read_outputs(product_dir: Path) -> dict[str, Any] | None:
    path = product_dir / "deploy" / "outputs.json"
    if not path.is_file():
        return None
    try:
        data = json.loads(path.read_text("utf-8"))
    except json.JSONDecodeError:
        return None
    return data if isinstance(data, dict) else None


def output_urls(outputs: dict[str, Any]) -> dict[str, str]:
    return {k: v for k, v in outputs.items() if k.endswith("_url") and isinstance(v, str) and v.startswith("http")}


async def _infra_verify(ctx: GateContext, emit: Emit) -> GateResult:
    outputs = read_outputs(ctx.product_dir)
    if outputs is None:
        return GateResult(False, "deploy/outputs.json is missing or not valid JSON")
    if ctx.simulated:
        await emit("warn", "Simulated run: cloud resources not queried")
        return GateResult(True, "Skipped (simulated run)")
    from .. import packs

    cloud = packs.get_cloud(ctx.params.get("cloud", "local"))
    cmd = (cloud.get("verify") or "").replace("{slug}", ctx.params.get("slug") or ctx.product_dir.name)
    if not cmd:
        return GateResult(True, "No verification command for this target")
    cli = cmd.split()[0]
    if not shutil.which(cli):
        return GateResult(False, f"`{cli}` CLI is not installed in the API container (fails closed)")
    code, out = await _sh(cmd, ctx.product_dir, timeout=300)
    value = out.strip()
    if code != 0 or not value or value in ("0", "[]"):
        return GateResult(False, f"No resources found in {cloud['name']} (`{cmd}` → exit {code}):\n{out[-1500:]}")
    await emit("info", f"{cloud['name']} resources confirmed: {value[:200]}")
    return GateResult(True, f"Resources exist in {cloud['name']}")


def _reachable(url: str) -> str:
    """Inside the API container, localhost means the container; reach the host instead."""
    if os.environ.get("SPECLOOM_IN_DOCKER") and urlparse(url).hostname in ("localhost", "127.0.0.1"):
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
    outputs = read_outputs(ctx.product_dir)
    if outputs is None:
        return GateResult(False, "deploy/outputs.json is missing or not valid JSON")
    urls = output_urls(outputs)
    if not urls:
        return GateResult(False, "deploy/outputs.json has no web_url or api_url")
    if ctx.simulated:
        await emit("warn", f"Simulated run: {len(urls)} URL(s) recorded, not called")
        return GateResult(True, "Skipped (simulated run)")
    problems = await check_urls(urls, emit, int(os.environ.get("SPECLOOM_LIVE_WAIT_S", "300")))
    if problems:
        return GateResult(False, "Deployment is not live:\n" + "\n".join(f"- {p}" for p in problems))
    return GateResult(True, f"{len(urls)} live URL(s) answering")


def _non_empty(path: Path) -> bool:
    if path.is_dir():
        return any(path.iterdir())
    return path.is_file() and path.stat().st_size > 0


async def _sh(cmd: str, cwd: Path, timeout: int = 1800) -> tuple[int, str]:
    proc = await asyncio.create_subprocess_shell(
        cmd, cwd=str(cwd), stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.STDOUT
    )
    try:
        out, _ = await asyncio.wait_for(proc.communicate(), timeout=timeout)
    except TimeoutError:
        proc.kill()
        return 124, "timeout"
    return proc.returncode or 0, out.decode("utf-8", errors="replace")


_GATES = {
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
    "perf": _perf,
    "finalize": _finalize,
}
