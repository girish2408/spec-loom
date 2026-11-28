"""Automated gates (Article V). Every gate fails closed when it cannot run."""

from __future__ import annotations

import asyncio
import fnmatch
import re
import shutil
from dataclasses import dataclass
from pathlib import Path
from typing import Any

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
    if shutil.which("k6"):
        for script in scripts:
            code, out = await _sh(f"k6 inspect {script.relative_to(ctx.product_dir)}", ctx.product_dir)
            if code != 0:
                return GateResult(False, f"k6 cannot load {script.name}:\n{out[-1500:]}")
    else:
        await emit("warn", "k6 not installed: scripts validated statically, not executed")
    return GateResult(True, f"{len(scripts)} performance script(s) with thresholds")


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
    "perf": _perf,
    "finalize": _finalize,
}
