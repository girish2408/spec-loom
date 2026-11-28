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
    from specloom.config import get_settings

    get_settings.cache_clear()
    from specloom.db import init_engine

    init_engine(os.environ["DATABASE_URL"])
    yield {"workspace": workspace, "sources": sources}
    get_settings.cache_clear()
    shutil.rmtree(workspace, ignore_errors=True)
