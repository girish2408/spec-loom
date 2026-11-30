"""Request classifier and Incoming log (docs/specs/governance.md §Incoming).

Every request is logged first and classified by explicit rules (no model call, so the same text always gets the same
answer and the reasons are visible). A person confirms the route: new product, change request, adoption, operations,
or an answer. Nothing turns into work without passing through this log.
"""

from __future__ import annotations

import re
from typing import Any

from sqlalchemy import select

from .db import session_scope
from .models import IncomingRequest

RULES: dict[str, list[str]] = {
    "security": [r"\bvulnerab", r"\bcve-\d", r"\bleak", r"\bbreach", r"\bexpos(ed|ure)\b", r"\binjection\b",
                 r"\bpen ?test", r"\bxss\b", r"\bcsrf\b"],
    "bug": [r"\bbug\b", r"\berror\b", r"\bbroken\b", r"\bfails?\b", r"\bfailing\b", r"\bcrash", r"\bexception\b",
            r"\bnot working\b", r"\bdoesn'?t work", r"\b500\b", r"\bwrong\b", r"\bregress"],
    "ops": [r"\brollback\b", r"\broll back\b", r"\brestart\b", r"\bdestroy\b", r"\bscale (up|down)\b",
            r"\bdowntime\b", r"\boutage\b", r"\bincident\b"],
    "infra": [r"\bdeploy", r"\benvironment\b", r"\bdns\b", r"\bcertificate\b", r"\bfirewall\b", r"\bvnet\b",
              r"\bkubernetes\b", r"\bcluster\b", r"\bcloud\b", r"\bterraform\b", r"\bserver\b"],
    "feature": [r"\badd\b", r"\bnew\b", r"\ballow\b", r"\bsupport\b", r"\bability to\b", r"\bfeature\b",
                r"\bbuild\b", r"\bcreate\b", r"\bi want\b", r"\bwe need\b"],
    "change": [r"\bchange\b", r"\bupdate\b", r"\bmodify\b", r"\brename\b", r"\breplace\b", r"\bmove\b",
               r"\bimprove\b", r"\bredesign\b"],
    "question": [r"^\s*(how|why|what|when|where|who|can|is|are|does|do)\b", r"\?\s*$"],
}
PRIORITY = ["security", "bug", "ops", "infra", "change", "feature", "question"]
DOOR = {"security": "change", "bug": "change", "ops": "ops", "infra": "change", "change": "change",
        "feature": "change", "question": "none"}


def _plain(pattern: str) -> str:
    return re.sub(r"\\b|\^|\$|\\s\*|\(|\)|\?", "", pattern).replace("|", "/")


def classify(text: str, has_product: bool) -> dict[str, Any]:
    lowered = text.lower()
    hits = {kind: [p for p in patterns if re.search(p, lowered, re.M)] for kind, patterns in RULES.items()}
    scores = {k: len(v) for k, v in hits.items() if v}
    if not scores:
        kind = "feature" if not has_product else "change"
        reasons = ["no keyword matched; defaulted by whether a product was named"]
        confidence = 0.3
    else:
        top = max(scores.values())
        kind = next(k for k in PRIORITY if scores.get(k) == top)
        reasons = [f"{k}: {', '.join(_plain(p) for p in v[:4])}" for k, v in hits.items() if v]
        confidence = round(min(0.95, 0.5 + 0.15 * top - 0.1 * (len(scores) - 1)), 2)
    door = DOOR[kind]
    if kind == "feature" and not has_product:
        door = "new"
    if re.search(r"\b(adopt|existing app|legacy|bring .* up to)\b", lowered):
        door, reasons = "adopt", [*reasons, "mentions an existing application"]
    return {"kind": kind, "door": door, "confidence": max(0.1, confidence), "reasons": reasons}


def log(text: str, actor: str, tenant: str = "default", source: str = "portal",
        product_path: str | None = None) -> dict[str, Any]:
    result = classify(text, bool(product_path))
    with session_scope() as s:
        row = IncomingRequest(tenant=tenant, text=text, source=source, product_path=product_path,
                              created_by=actor, **result)
        s.add(row)
        s.flush()
        return _dict(row)


def route(request_id: int, tenant: str, status: str, routed_to: str | None, kind: str | None = None) -> dict[str, Any]:
    with session_scope() as s:
        row = s.get(IncomingRequest, request_id)
        if row is None or row.tenant != tenant:
            raise KeyError(request_id)
        row.status, row.routed_to = status, routed_to
        if kind:
            row.kind = kind  # a person corrected the classifier: kept, and visible in the log
        return _dict(row)


def listing(tenant: str, status: str | None = None, limit: int = 200) -> list[dict[str, Any]]:
    with session_scope() as s:
        q = select(IncomingRequest).where(IncomingRequest.tenant == tenant)
        if status:
            q = q.where(IncomingRequest.status == status)
        return [_dict(r) for r in s.scalars(q.order_by(IncomingRequest.id.desc()).limit(limit))]


def _dict(r: IncomingRequest) -> dict[str, Any]:
    return {"id": r.id, "text": r.text, "source": r.source, "kind": r.kind, "door": r.door,
            "confidence": r.confidence, "reasons": r.reasons, "product_path": r.product_path, "status": r.status,
            "routed_to": r.routed_to, "created_by": r.created_by, "created_at": r.created_at.isoformat()}
