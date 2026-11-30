"""Request classifier + Incoming log."""

from __future__ import annotations

import pytest
from fastapi.testclient import TestClient

from specloom.incoming import classify
from specloom.main import app


@pytest.mark.parametrize(("text", "has_product", "kind", "door"), [
    ("Checkout fails with a 500 error when the card is declined", True, "bug", "change"),
    ("We need a loyalty points feature", True, "feature", "change"),
    ("Build a clinic booking app", False, "feature", "new"),
    ("Rollback production, there is an outage", True, "ops", "ops"),
    ("How do I reset my password?", True, "question", "none"),
    ("Our login page may be vulnerable to XSS", True, "security", "change"),
    ("Bring our legacy Java app up to company standards", False, "feature", "adopt"),
])
def test_classifier(text, has_product, kind, door):
    result = classify(text, has_product)
    assert (result["kind"], result["door"]) == (kind, door)
    assert result["reasons"] and 0 < result["confidence"] <= 0.95


def test_incoming_log_and_route(isolated_env):
    with TestClient(app) as client:
        row = client.post("/incoming", json={"text": "Payments page crashes on Safari", "source": "email"}).json()
        assert row["kind"] == "bug" and row["status"] == "new"
        routed = client.post(f"/incoming/{row['id']}", json={"status": "routed", "routed_to": "CR-004"}).json()
        assert routed["routed_to"] == "CR-004"
        assert client.get("/incoming?status=routed").json()[0]["id"] == row["id"]
        assert client.post("/incoming/999", json={"status": "rejected"}).status_code == 404
