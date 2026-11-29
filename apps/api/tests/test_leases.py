"""Several workers: one owner per run, hand-over when a worker dies, commands go to the owner (leases.py)."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta

import pytest
from fastapi.testclient import TestClient

from specloom import leases, worker
from specloom.db import session_scope
from specloom.main import app
from specloom.models import Run
from tests.test_e2e import NEW


@pytest.fixture
def run_id(isolated_env) -> int:
    with TestClient(app) as client:
        return client.post("/projects", json={**NEW, "features": ["Book slot"]}).json()["run_id"]


def _as(monkeypatch: pytest.MonkeyPatch, name: str) -> None:
    monkeypatch.setattr(leases, "WORKER_ID", name)


def test_one_owner_at_a_time_and_takeover_after_expiry(run_id: int, monkeypatch: pytest.MonkeyPatch):
    _as(monkeypatch, "worker-a")
    assert leases.claim(run_id)
    _as(monkeypatch, "worker-b")
    assert not leases.claim(run_id) and not leases.renew(run_id)
    with session_scope() as s:  # worker-a dies: its lease runs out
        run = s.get(Run, run_id)
        run.status = "running"
        run.lease_until = datetime.now(UTC) - timedelta(seconds=1)
    assert run_id in leases.orphans()
    assert leases.claim(run_id) and leases.owner(run_id) == "worker-b"
    _as(monkeypatch, "worker-a")
    assert not leases.renew(run_id)  # the old owner learns it lost the run and stops


def test_commands_are_claimed_only_by_the_owner(run_id: int, monkeypatch: pytest.MonkeyPatch):
    _as(monkeypatch, "worker-a")
    assert leases.claim(run_id)
    worker.enqueue(run_id, "wake", "ana")
    _as(monkeypatch, "worker-b")
    assert worker._claim() == []
    _as(monkeypatch, "worker-a")
    claimed = worker._claim()
    assert [c[2] for c in claimed] == ["wake"] and worker._claim() == []  # claimed exactly once


def test_capabilities_count_online_workers(isolated_env, monkeypatch: pytest.MonkeyPatch):
    for name in ("worker-a", "worker-b"):
        _as(monkeypatch, name)
        worker.publish_status()
    caps = worker.capabilities(embedded=False)
    assert caps["worker_online"] and caps["workers_online"] == 2
    assert {w["id"] for w in caps["workers"]} == {"worker-a", "worker-b"}
