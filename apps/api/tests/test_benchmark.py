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
