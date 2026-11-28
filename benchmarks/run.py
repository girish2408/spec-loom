"""SpecLoom benchmark: run the reference ideas end to end and report delivery quality and cost.

Usage:
  python benchmarks/run.py --api http://localhost:8000 --harness claude_code --target local --limit 5
  python benchmarks/run.py --api http://localhost:8000 --token slt_... --out benchmarks/results
"""

from __future__ import annotations

import argparse
import json
import statistics
import time
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import httpx
import yaml

HERE = Path(__file__).resolve().parent


def run_idea(client: Any, idea: dict, harness: str, target: str, timeout_s: int, approve: bool) -> dict:
    started = time.time()
    payload = {"door": "new", "harness": harness, "deploy_target": target, "autonomy": "L2" if approve else "L3",
               **{k: idea[k] for k in ("name", "description", "platforms", "features")}}
    created = client.post("/projects", json=payload)
    if created.status_code != 201:
        return {"idea": idea["name"], "status": "not_started", "error": created.text[:500]}
    run_id = created.json()["run_id"]
    client.post(f"/runs/{run_id}/actions", json={"action": "start"})
    detail: dict = {}
    while time.time() - started < timeout_s:
        detail = client.get(f"/runs/{run_id}").json()
        if approve:
            for appr in detail["approvals"]:
                if appr["status"] == "pending":
                    client.post(f"/approvals/{appr['id']}", json={"decision": "approved", "comment": "benchmark"})
        if detail["run"]["status"] in ("passed", "failed", "cancelled"):
            break
        time.sleep(2)
    else:
        client.post(f"/runs/{run_id}/actions", json={"action": "cancel"})
    nodes = detail.get("nodes", [])
    gates = [n for n in nodes if n["handler"] == "gate"]
    return {
        "idea": idea["name"], "run_id": run_id, "status": detail.get("run", {}).get("status", "timeout"),
        "minutes": round((time.time() - started) / 60, 1),
        "cost_usd": detail.get("run", {}).get("spent_usd", 0.0),
        "cost_estimated": detail.get("run", {}).get("cost_estimated", False),
        "tasks": len([n for n in nodes if n["handler"] == "agent"]),
        "task_loops": sum(max(0, n.get("task_loops", 0) - 1) for n in nodes),
        "fix_loops": sum(n.get("gate_loops", 0) for n in nodes),
        "gates_passed_first_time": sum(1 for g in gates if g["status"] == "passed" and not g.get("gate_loops")),
        "gates": len(gates),
        "failed": [n["key"] for n in nodes if n["status"] == "failed"],
    }


def summarise(results: list[dict]) -> dict:
    done = [r for r in results if r["status"] in ("passed", "failed")]
    passed = [r for r in done if r["status"] == "passed"]
    gates = sum(r.get("gates", 0) for r in done) or 1
    return {
        "ideas": len(results),
        "delivery_rate": round(len(passed) / len(results), 3) if results else 0.0,
        "first_time_gate_pass_rate": round(sum(r.get("gates_passed_first_time", 0) for r in done) / gates, 3),
        "median_minutes": statistics.median([r["minutes"] for r in passed]) if passed else None,
        "median_cost_usd": statistics.median([r["cost_usd"] for r in passed]) if passed else None,
        "task_loops_total": sum(r.get("task_loops", 0) for r in done),
        "fix_loops_total": sum(r.get("fix_loops", 0) for r in done),
        "most_common_failures": sorted({f for r in done for f in r.get("failed", [])}),
    }


def report_markdown(meta: dict, summary: dict, results: list[dict]) -> str:
    lines = [f"# SpecLoom benchmark — {meta['when']}", "",
             f"Harness `{meta['harness']}` · target `{meta['target']}` · {summary['ideas']} ideas", "",
             "| Metric | Value |", "|---|---|"]
    for k, v in summary.items():
        lines.append(f"| {k.replace('_', ' ')} | {v} |")
    lines += ["", "| Idea | Status | Minutes | Cost | Task loops | Fix loops | Gates 1st time | Failed |",
              "|---|---|---|---|---|---|---|---|"]
    for r in results:
        cost = f"${r.get('cost_usd', 0):.2f}{'*' if r.get('cost_estimated') else ''}"
        lines.append(f"| {r['idea']} | {r['status']} | {r.get('minutes', '')} | {cost} | {r.get('task_loops', '')} | "
                     f"{r.get('fix_loops', '')} | {r.get('gates_passed_first_time', '')}/{r.get('gates', '')} | "
                     f"{', '.join(r.get('failed', [])) or '—'} |")
    lines += ["", "`*` cost partly estimated (the harness did not report usage)."]
    return "\n".join(lines) + "\n"


def run_benchmark(client: Any, harness: str, target: str, limit: int | None, timeout_s: int, approve: bool,
                  out: Path | None) -> dict:
    ideas = yaml.safe_load((HERE / "ideas.yaml").read_text())[: limit or None]
    results = [run_idea(client, idea, harness, target, timeout_s, approve) for idea in ideas]
    meta = {"when": datetime.now(UTC).strftime("%Y-%m-%d %H:%M UTC"), "harness": harness, "target": target}
    summary = summarise(results)
    if out:
        out.mkdir(parents=True, exist_ok=True)
        stamp = datetime.now(UTC).strftime("%Y%m%d-%H%M")
        (out / f"benchmark-{stamp}.json").write_text(json.dumps({"meta": meta, "summary": summary,
                                                                  "results": results}, indent=2))
        (out / f"benchmark-{stamp}.md").write_text(report_markdown(meta, summary, results))
    return {"meta": meta, "summary": summary, "results": results}


def main() -> None:
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--api", default="http://localhost:8000")
    p.add_argument("--token", default=None)
    p.add_argument("--harness", default="simulated")
    p.add_argument("--target", default="local")
    p.add_argument("--limit", type=int, default=None)
    p.add_argument("--timeout-min", type=int, default=120)
    p.add_argument("--approve", action="store_true", help="run at L2 and auto-approve (exercises the review path)")
    p.add_argument("--out", type=Path, default=HERE / "results")
    args = p.parse_args()
    headers = {"Authorization": f"Bearer {args.token}"} if args.token else {}
    with httpx.Client(base_url=args.api, headers=headers, timeout=60) as client:
        result = run_benchmark(client, args.harness, args.target, args.limit, args.timeout_min * 60, args.approve,
                               args.out)
    print(json.dumps(result["summary"], indent=2))


if __name__ == "__main__":
    main()
