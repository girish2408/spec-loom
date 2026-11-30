from __future__ import annotations

import os
import shutil
from pathlib import Path

import pytest

REPO_ROOT = Path(__file__).resolve().parents[3]


@pytest.fixture(autouse=True)
def isolated_env(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    """Each test gets its own database, workspace and sources folder outside the framework tree."""
    workspace = tmp_path / "SpecLoomProjects"
    sources = tmp_path / "sources"
    sources.mkdir()
    monkeypatch.setenv("SPECLOOM_FRAMEWORK_ROOT", str(REPO_ROOT))
    monkeypatch.setenv("SPECLOOM_PACKS_DIR", str(REPO_ROOT / "packs"))
    monkeypatch.setenv("SPECLOOM_WORKSPACE", str(workspace))
    monkeypatch.setenv("SPECLOOM_SOURCES", str(sources))
    monkeypatch.setenv("DATABASE_URL", f"sqlite:///{tmp_path / 'test.db'}")
    monkeypatch.setenv("SPECLOOM_SIM_FAST", "1")
    monkeypatch.setenv("SPECLOOM_AUTH", "none")  # tests that check auth switch to token mode themselves
    monkeypatch.setenv("SPECLOOM_ALLOW_NO_AUTH", "1")
    monkeypatch.setenv("SPECLOOM_RATE_LIMIT", "off")
    from specloom.config import get_settings

    get_settings.cache_clear()
    from specloom.db import init_engine

    init_engine(os.environ["DATABASE_URL"])
    yield {"workspace": workspace, "sources": sources}
    get_settings.cache_clear()
    shutil.rmtree(workspace, ignore_errors=True)


# Tests that drive whole runs through the scheduler (seconds to a minute each). `pytest -m "not slow"` gives the
# fast feedback loop; CI runs both (docs: CONTRIBUTING.md).
SLOW_MODULES = {"test_e2e.py", "test_fix_loop.py", "test_benchmark.py"}
SLOW_TESTS = {
    "test_portability.py::test_deferred_product_then_move_to_cloud",
    "test_governance.py::test_full_lifecycle_baseline_cr_ledger",
    "test_governance.py::test_review_comment_becomes_a_lesson_applied_to_the_next_project",
    "test_enterprise.py::test_request_changes_sends_comments_back_and_asks_again",
    "test_enterprise.py::test_rollback_and_destroy_are_ops_runs",
    "test_enterprise.py::test_worker_resumes_live_runs_after_restart",
    "test_enterprise.py::test_token_mode_enforces_roles",
    "test_end_to_end_delivery.py::test_idea_plus_cloud_plus_guidelines_runs_to_a_deployment",
    "test_end_to_end_delivery.py::test_live_health_really_calls_urls",
    "test_tenancy.py::test_companies_cannot_see_each_other",
}


def pytest_collection_modifyitems(config, items):
    for item in items:
        module = item.nodeid.split("::")[0].rsplit("/", 1)[-1]
        name = f"{module}::{item.name.split('[')[0]}"
        if module in SLOW_MODULES or name in SLOW_TESTS:
            item.add_marker(pytest.mark.slow)
