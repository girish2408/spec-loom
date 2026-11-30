from __future__ import annotations

import importlib.util
from pathlib import Path

from fastapi.testclient import TestClient

from specloom.main import app

BENCH = Path(__file__).resolve().parents[3] / "benchmarks" / "run.py"


def test_benchmark_runner_produces_a_report(isolated_env, tmp_path):
    spec = importlib.util.spec_from_file_location("bench", BENCH)
    bench = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(bench)
    with TestClient(app) as client:
        result = bench.run_benchmark(client, "simulated", "local", 2, 120, approve=True, out=tmp_path)
    assert result["summary"]["ideas"] == 2 and result["summary"]["delivery_rate"] == 1.0
    report = next(tmp_path.glob("*.md")).read_text()
    assert "ClinicQ" in report and "delivery rate" in report


def test_scorecard_and_regression_check():
    spec = importlib.util.spec_from_file_location("bench_unit", BENCH)
    bench = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(bench)
    summary = {"delivery_rate": 0.65, "first_time_gate_pass_rate": 0.8, "median_cost_usd": 9.0, "median_minutes": 70}
    card = {r["metric"]: r["met"] for r in bench.scorecard(summary, bench.load_targets())}
    assert card == {"delivery_rate": False, "first_time_gate_pass_rate": True, "median_cost_usd": True,
                    "median_minutes": True}
    baseline = {"delivery_rate": 0.8, "first_time_gate_pass_rate": 0.8, "median_cost_usd": 5.0, "median_minutes": 70}
    problems = bench.compare(summary, baseline)
    assert any("delivery_rate" in p for p in problems) and any("median_cost_usd" in p for p in problems)
    assert bench.compare(baseline, baseline) == []


def test_harness_parity_flags_a_lagging_harness():
    spec = importlib.util.spec_from_file_location("bench_parity", BENCH)
    bench = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(bench)
    rec = lambda h, d, g: {"meta": {"harness": h}, "summary": {"delivery_rate": d, "first_time_gate_pass_rate": g}}  # noqa: E731
    ok = bench.parity([rec("claude_code", 0.9, 0.8), rec("codex", 0.85, 0.75)])
    assert ok["problems"] == [] and "claude_code" in ok["markdown"]
    bad = bench.parity([rec("claude_code", 0.9, 0.8), rec("generic", 0.6, 0.8)])
    assert len(bad["problems"]) == 1 and "generic" in bad["problems"][0]
