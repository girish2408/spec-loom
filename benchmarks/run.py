"""SpecLoom benchmark: run the reference ideas end to end and report delivery quality and cost.

Usage:
  python benchmarks/run.py --api http://localhost:8000 --harness claude_code --target local --limit 5
  python benchmarks/run.py --api http://localhost:8000 --token slt_... --out benchmarks/results --parallel 3
  python benchmarks/run.py ... --compare benchmarks/baseline-claude_code.json   # exit 1 on a regression
  python benchmarks/run.py ... --save-baseline                                   # this run becomes the baseline

Every run is scored against benchmarks/targets.yaml and appended to results/history.jsonl, so a change to a
playbook, a model or SpecLoom itself is measured like a regression test.
"""

from __future__ import annotations

import argparse
import json
import statistics
import sys
import time
from concurrent.futures import ThreadPoolExecutor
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
        "approvals": len(detail.get("approvals", [])),
        "review_rounds": max([a.get("round", 1) for a in detail.get("approvals", [])] or [0]),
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


def load_targets() -> dict:
    path = HERE / "targets.yaml"
    return yaml.safe_load(path.read_text()) if path.is_file() else {}


def scorecard(summary: dict, targets: dict) -> list[dict]:
    """Each target: met or not. `min` targets must be reached, `max` targets must not be exceeded."""
    rows = []
    for metric, rule in targets.items():
        value = summary.get(metric)
        if value is None:
            rows.append({"metric": metric, "value": None, "target": rule, "met": False})
            continue
        met = value >= rule["min"] if "min" in rule else value <= rule["max"]
        rows.append({"metric": metric, "value": value, "target": rule, "met": bool(met)})
    return rows


REGRESSION = {  # how much worse than the baseline is still acceptable
    "delivery_rate": ("drop", 0.10),
    "first_time_gate_pass_rate": ("drop", 0.10),
    "median_cost_usd": ("rise_pct", 0.50),
    "median_minutes": ("rise_pct", 0.50),
}


def compare(summary: dict, baseline: dict) -> list[str]:
    problems = []
    for metric, (kind, allowed) in REGRESSION.items():
        new, old = summary.get(metric), baseline.get(metric)
        if new is None or old is None:
            continue
        if kind == "drop" and new < old - allowed:
            problems.append(f"{metric} fell from {old} to {new} (more than {allowed})")
        if kind == "rise_pct" and old > 0 and new > old * (1 + allowed):
            problems.append(f"{metric} rose from {old} to {new} (more than {int(allowed * 100)}%)")
    return problems


def report_markdown(meta: dict, summary: dict, results: list[dict], card: list[dict] | None = None,
                    regressions: list[str] | None = None) -> str:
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
    if card:
        lines += ["", "## Scorecard (benchmarks/targets.yaml)", "", "| Metric | Value | Target | Met |", "|---|---|---|---|"]
        for row in card:
            rule = row["target"]
            target = f">= {rule['min']}" if "min" in rule else f"<= {rule['max']}"
            lines.append(f"| {row['metric'].replace('_', ' ')} | {row['value']} | {target} | {'✅' if row['met'] else '❌'} |")
    if regressions is not None:
        lines += ["", "## Against the baseline", ""]
        lines += [f"- ❌ {r}" for r in regressions] or ["- ✅ no regression"]
    return "\n".join(lines) + "\n"


def run_benchmark(client: Any, harness: str, target: str, limit: int | None, timeout_s: int, approve: bool,
                  out: Path | None, parallel: int = 1, baseline: dict | None = None) -> dict:
    ideas = yaml.safe_load((HERE / "ideas.yaml").read_text())[: limit or None]
    with ThreadPoolExecutor(max_workers=max(1, parallel)) as pool:
        results = list(pool.map(lambda idea: run_idea(client, idea, harness, target, timeout_s, approve), ideas))
    meta = {"when": datetime.now(UTC).strftime("%Y-%m-%d %H:%M UTC"), "harness": harness, "target": target}
    summary = summarise(results)
    card = scorecard(summary, load_targets())
    regressions = compare(summary, baseline["summary"]) if baseline else None
    record = {"meta": meta, "summary": summary, "scorecard": card, "regressions": regressions, "results": results}
    if out:
        out.mkdir(parents=True, exist_ok=True)
        stamp = datetime.now(UTC).strftime("%Y%m%d-%H%M")
        (out / f"benchmark-{stamp}.json").write_text(json.dumps(record, indent=2))
        (out / f"benchmark-{stamp}.md").write_text(report_markdown(meta, summary, results, card, regressions))
        with (out / "history.jsonl").open("a", encoding="utf-8") as fh:
            fh.write(json.dumps({"meta": meta, "summary": summary}) + "\n")
    return record


PARITY_GAP = {"delivery_rate": 0.15, "first_time_gate_pass_rate": 0.20}  # max gap to the best harness


def parity(records: list[dict]) -> dict:
    """Compare the same ideas run on several harnesses: is any harness clearly worse than the best?"""
    rows = [{"harness": r["meta"]["harness"], **r["summary"]} for r in records]
    problems = []
    for metric, gap in PARITY_GAP.items():
        values = [row.get(metric) for row in rows if row.get(metric) is not None]
        if not values:
            continue
        best = max(values)
        problems += [f"{row['harness']}: {metric} {row[metric]} is more than {gap} below the best ({best})"
                     for row in rows if row.get(metric) is not None and row[metric] < best - gap]
    lines = ["# Harness parity", "", "| Harness | Delivery rate | Gates 1st time | Median cost | Median minutes |",
             "|---|---|---|---|---|"]
    lines += [f"| {r['harness']} | {r.get('delivery_rate')} | {r.get('first_time_gate_pass_rate')} | "
              f"{r.get('median_cost_usd')} | {r.get('median_minutes')} |" for r in rows]
    lines += ["", *([f"- ❌ {p}" for p in problems] or ["- ✅ every harness is within the parity gap"])]
    return {"rows": rows, "problems": problems, "markdown": "\n".join(lines) + "\n"}


def main() -> None:
    if len(sys.argv) > 1 and sys.argv[1] == "parity":  # python benchmarks/run.py parity a.json b.json ...
        result = parity([json.loads(Path(f).read_text()) for f in sys.argv[2:]])
        print(result["markdown"])
        sys.exit(1 if result["problems"] else 0)
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--api", default="http://localhost:8000")
    p.add_argument("--token", default=None)
    p.add_argument("--harness", default="simulated")
    p.add_argument("--target", default="local")
    p.add_argument("--limit", type=int, default=None)
    p.add_argument("--timeout-min", type=int, default=120)
    p.add_argument("--approve", action="store_true", help="run at L2 and auto-approve (exercises the review path)")
    p.add_argument("--out", type=Path, default=HERE / "results")
    p.add_argument("--parallel", type=int, default=1, help="ideas run at the same time")
    p.add_argument("--compare", type=Path, default=None, help="baseline JSON; exit 1 on a regression")
    p.add_argument("--save-baseline", action="store_true", help="write this run as the baseline for this harness")
    p.add_argument("--strict", action="store_true", help="exit 1 when any scorecard target is missed")
    args = p.parse_args()
    headers = {"Authorization": f"Bearer {args.token}"} if args.token else {}
    baseline = json.loads(args.compare.read_text()) if args.compare and args.compare.is_file() else None
    with httpx.Client(base_url=args.api, headers=headers, timeout=60) as client:
        result = run_benchmark(client, args.harness, args.target, args.limit, args.timeout_min * 60, args.approve,
                               args.out, args.parallel, baseline)
    print(json.dumps({"summary": result["summary"], "scorecard": result["scorecard"],
                      "regressions": result["regressions"]}, indent=2))
    if args.save_baseline:
        target = HERE / f"baseline-{args.harness}.json"
        target.write_text(json.dumps({"meta": result["meta"], "summary": result["summary"]}, indent=2))
        print(f"baseline saved to {target}")
    if result["regressions"]:
        sys.exit(1)
    if args.strict and not all(row["met"] for row in result["scorecard"]):
        sys.exit(1)


if __name__ == "__main__":
    main()
