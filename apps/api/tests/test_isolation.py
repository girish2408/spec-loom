"""Isolation: SpecLoom's own sandbox engine, gVisor runtime, and credentials only for deploy steps (enterprise.md §1)."""

from __future__ import annotations

from pathlib import Path

import pytest

from specloom import packs
from specloom.runner.engine import _deploy_scope
from specloom.sandbox import Mount, Sandbox, docker_access


def test_sandbox_argv_is_locked_down_and_supports_gvisor(tmp_path: Path):
    box = Sandbox(mode="docker", image="img", runtime="runsc")
    argv = box.docker_argv(["true"], tmp_path, {"ANTHROPIC_API_KEY": "x"}, [], "n")
    joined = " ".join(argv)
    for flag in ("--cap-drop ALL", "no-new-privileges", "--read-only", "--user 10001:10001", "--runtime runsc"):
        assert flag in joined
    assert "ANTHROPIC_API_KEY=x" not in joined and "-e ANTHROPIC_API_KEY" in joined  # values never on argv
    assert "docker.sock" not in joined


def test_deploy_to_local_uses_the_isolated_engine_not_the_host(monkeypatch: pytest.MonkeyPatch, tmp_path: Path):
    monkeypatch.setenv("DOCKER_HOST", "tcp://docker:2376")
    monkeypatch.setenv("DOCKER_CERT_PATH", "/certs/client")
    monkeypatch.delenv("SPECLOOM_DEPLOY_DOCKER", raising=False)
    access = docker_access()
    assert access.network == "host" and access.env_values["DOCKER_HOST"] == "tcp://localhost:2376"
    assert [m.target for m in access.mounts] == ["/certs/client"] and not access.groups
    argv = Sandbox(mode="docker", image="img").docker_argv(["true"], tmp_path, {}, access.mounts, "n",
                                                           access.groups, access.network, access.env_values)
    joined = " ".join(argv)
    assert "--network host" in joined and "--add-host" not in joined and "/var/run/docker.sock" not in joined


def test_pip_mode_gives_only_the_deploy_step_this_machines_docker(monkeypatch: pytest.MonkeyPatch, tmp_path: Path):
    sock = tmp_path / "docker.sock"
    sock.write_text("")
    monkeypatch.delenv("DOCKER_HOST", raising=False)
    monkeypatch.setenv("SPECLOOM_DOCKER_SOCKET", str(sock))
    access = docker_access()
    assert access.mounts == [Mount(sock, "/var/run/docker.sock", read_only=False)] and access.groups


@pytest.mark.parametrize(("playbook", "creds"), [("T17", True), ("OP-destroy", True), ("build", False),
                                                 ("AD-stack", False), ("T15", False), ("T11", False)])
def test_only_deploy_steps_get_cloud_credentials(playbook: str, creds: bool):
    scope = _deploy_scope({"playbook": playbook}, {"product": {"deploy_target": "azure"}})
    azure = packs.get_cloud("azure")
    assert bool(scope["credentials"]) is creds
    if creds:
        assert set(azure["credentials"]) <= set(scope["credentials"])
    assert scope["docker_access"] is False
    local = _deploy_scope({"playbook": playbook}, {"product": {"deploy_target": "local"}})
    assert local["docker_access"] is creds
