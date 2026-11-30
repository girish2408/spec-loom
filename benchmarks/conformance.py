"""Conformance run for certified stacks (docs/specs/practices.md §6).

Builds each golden project (benchmarks/golden-projects/<stack>/golden.yaml) from scratch on a running SpecLoom with a
real harness, then reads the practices gate's report and checks the certification bar (score, required failures).

    python benchmarks/conformance.py --harness claude_code --stack standard --out conformance-results
    python benchmarks/conformance.py publish conformance-results/*.json   # markdown scoreboard, exit 1 on a miss
"""

from __future__ import annotations

import argparse
import json
import sys
import time
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import httpx
import yaml

HERE = Path(__file__).resolve().parent
GOLDEN = HERE / "golden-projects"


def golden(stack: str) -> dict:
    return yaml.safe_load((GOLDEN / stack / "golden.yaml").read_text("utf-8"))


def run(client: Any, stack: str, harness: str, timeout_s: int) -> dict:
    spec = golden(stack)
    started = time.time()
    created = client.post("/projects", json={**spec["intake"], "harness": harness})
    if created.status_code != 201:
        return {"stack": stack, "status": "not_started", "error": created.text[:500]}
    run_id, product = created.json()["run_id"], created.json()["workspace_path"]
    client.post(f"/runs/{run_id}/actions", json={"action": "start"})
    detail: dict = {}
    while time.time() - started < timeout_s:
        detail = client.get(f"/runs/{run_id}").json()
        for appr in detail.get("approvals", []):
            if appr["status"] == "pending":
                client.post(f"/approvals/{appr['id']}", json={"decision": "approved", "comment": "conformance run"})
        if detail["run"]["status"] in ("passed", "failed", "cancelled"):
            break
        time.sleep(5)
    else:
        client.post(f"/runs/{run_id}/actions", json={"action": "cancel"})
    report = client.get("/products/practices", params={"product": product})
    conf = report.json() if report.status_code == 200 else {}
    return {"stack": stack, "run_id": run_id, "status": detail.get("run", {}).get("status", "timeout"),
            "minutes": round((time.time() - started) / 60, 1), "cost_usd": detail.get("run", {}).get("spent_usd"),
            "score": conf.get("score"), "by_pack": conf.get("by_pack", {}), "counts": conf.get("counts", {}),
            "required_failed": [f"{r['rule']} {r['title']}" for r in conf.get("required_failed", [])],
            "certify": spec["certify"], "date": datetime.now(UTC).date().isoformat(), "harness": harness}


def verdict(result: dict) -> tuple[bool, str]:
    bar = result.get("certify") or {}
    if result.get("score") is None:
        return False, f"no conformance report ({result.get('status')})"
    if result["score"] < bar.get("min_score", 85):
        return False, f"score {result['score']} < {bar.get('min_score', 85)}"
    if len(result.get("required_failed") or []) > bar.get("required_failures", 0):
        return False, f"{len(result['required_failed'])} required rule(s) failing"
    return True, "certified"


def publish(results: list[dict]) -> tuple[str, bool]:
    lines = ["# Certified stack conformance", "", f"Run {datetime.now(UTC).date().isoformat()}. "
             "Each certified stack's golden project (web + mobile + backend) is built from scratch and checked by the "
             "practices gate.", "", "| Stack | Score | Required failing | Run | Minutes | Verdict |",
             "|---|---|---|---|---|---|"]
    ok_all = True
    for r in sorted(results, key=lambda x: x["stack"]):
        ok, why = verdict(r)
        ok_all &= ok
        lines.append(f"| `{r['stack']}` | {r.get('score', 'n/a')} | {len(r.get('required_failed') or [])} | "
                     f"{r.get('status')} | {r.get('minutes')} | {'✅' if ok else '❌'} {why} |")
    for r in results:
        if r.get("by_pack"):
            lines += ["", f"**{r['stack']}** by pack: " + ", ".join(f"{k} {v}" for k, v in r["by_pack"].items())]
        for item in (r.get("required_failed") or [])[:15]:
            lines.append(f"- ❌ {item}")
    return "\n".join(lines) + "\n", ok_all


def main() -> None:
    if len(sys.argv) > 1 and sys.argv[1] == "publish":
        text, ok = publish([json.loads(Path(f).read_text()) for f in sys.argv[2:]])
        print(text)
        sys.exit(0 if ok else 1)
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--api", default="http://localhost:8000")
    p.add_argument("--token", default=None)
    p.add_argument("--harness", default="claude_code")
    p.add_argument("--stack", action="append", help="certified stack(s) to run (default: every golden project)")
    p.add_argument("--timeout-min", type=int, default=240)
    p.add_argument("--out", type=Path, default=HERE / "conformance-results")
    a = p.parse_args()
    stacks = a.stack or sorted(d.name for d in GOLDEN.iterdir() if (d / "golden.yaml").is_file())
    headers = {"Authorization": f"Bearer {a.token}"} if a.token else {}
    a.out.mkdir(parents=True, exist_ok=True)
    with httpx.Client(base_url=a.api, headers=headers, timeout=60) as client:
        for stack in stacks:
            result = run(client, stack, a.harness, a.timeout_min * 60)
            (a.out / f"conformance-{stack}.json").write_text(json.dumps(result, indent=2))
            print(stack, *verdict(result))


if __name__ == "__main__":
    main()
