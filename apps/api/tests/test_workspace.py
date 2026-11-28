from __future__ import annotations

import pytest

from specloom import workspace
from specloom.config import get_settings


def test_product_is_outside_framework_and_a_git_repo(isolated_env):
    path = workspace.unique_dir("clinicq")
    workspace.init_product(path, "ClinicQ", "Demo")
    framework = get_settings().framework_root
    assert framework not in path.parents
    assert (path / ".git").exists()
    assert not any("specloom" in p.name.lower() for p in path.rglob("*") if ".git" not in p.parts)


def test_refuses_product_inside_framework(monkeypatch):
    monkeypatch.setenv("SPECLOOM_WORKSPACE", str(get_settings().framework_root / "workspace"))
    get_settings.cache_clear()
    with pytest.raises(workspace.WorkspaceError, match="inside the SpecLoom source tree"):
        workspace.unique_dir("bad")


def test_source_must_be_under_sources_root(isolated_env):
    (isolated_env["sources"] / "legacy").mkdir()
    assert workspace.resolve_source("legacy", None, "legacy").name == "legacy"
    with pytest.raises(workspace.WorkspaceError):
        workspace.resolve_source("../../etc", None, "x")


def test_read_product_file_blocks_traversal(isolated_env):
    path = workspace.unique_dir("p")
    workspace.init_product(path, "P", "d")
    with pytest.raises(workspace.WorkspaceError):
        workspace.read_product_file(path, "../../etc/passwd")
