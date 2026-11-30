"""Persistent data model. See docs/specs/architecture.md §2."""

from __future__ import annotations

from datetime import UTC, datetime

from sqlalchemy import JSON, DateTime, Float, ForeignKey, Integer, String, Text, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column

from .db import Base


def utcnow() -> datetime:
    return datetime.now(UTC)


class Project(Base):
    __tablename__ = "projects"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    org_id: Mapped[str] = mapped_column(String(64), default="local")
    tenant: Mapped[str] = mapped_column(String(40), default="default", index=True)
    name: Mapped[str] = mapped_column(String(200))
    slug: Mapped[str] = mapped_column(String(120))
    door: Mapped[str] = mapped_column(String(16))  # new | change | adopt
    workspace_path: Mapped[str] = mapped_column(Text)
    source: Mapped[str | None] = mapped_column(Text, nullable=True)
    stack: Mapped[str] = mapped_column(String(64))
    guardrails: Mapped[str] = mapped_column(String(64))
    org_profile: Mapped[str] = mapped_column(String(64))
    intake: Mapped[dict] = mapped_column(JSON, default=dict)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)


class Run(Base):
    __tablename__ = "runs"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    project_id: Mapped[int] = mapped_column(ForeignKey("projects.id"))
    status: Mapped[str] = mapped_column(String(16), default="draft")
    harness: Mapped[str] = mapped_column(String(32))
    autonomy: Mapped[str] = mapped_column(String(4), default="L2")
    budget_usd: Mapped[float] = mapped_column(Float, default=300.0)
    spent_usd: Mapped[float] = mapped_column(Float, default=0.0)
    max_parallel: Mapped[int] = mapped_column(Integer, default=4)
    branch: Mapped[str | None] = mapped_column(String(200), nullable=True)
    dot: Mapped[str] = mapped_column(Text, default="")
    error: Mapped[str | None] = mapped_column(Text, nullable=True)
    kind: Mapped[str | None] = mapped_column(String(16), nullable=True)  # delivery | ops
    work_ref: Mapped[str | None] = mapped_column(String(200), nullable=True)  # branch tasks merge into
    base_commit: Mapped[str | None] = mapped_column(String(64), nullable=True)  # product HEAD when the run began
    framework_version: Mapped[str | None] = mapped_column(String(40), nullable=True)  # SpecLoom + packs version
    cost_estimated: Mapped[bool | None] = mapped_column(nullable=True, default=False)
    created_by: Mapped[str | None] = mapped_column(String(200), nullable=True)
    heartbeat_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    # Which worker runs this right now (leases.py): renewed every scheduler tick, taken over when it expires
    lease_owner: Mapped[str | None] = mapped_column(String(120), nullable=True)
    lease_until: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    started_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    finished_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)


class Node(Base):
    __tablename__ = "nodes"
    __table_args__ = (UniqueConstraint("run_id", "key"),)

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    run_id: Mapped[int] = mapped_column(ForeignKey("runs.id"), index=True)
    key: Mapped[str] = mapped_column(String(120))
    title: Mapped[str] = mapped_column(String(240))
    wave: Mapped[int] = mapped_column(Integer)
    lane: Mapped[str] = mapped_column(String(40))
    role: Mapped[str] = mapped_column(String(40))
    handler: Mapped[str] = mapped_column(String(16))  # agent | gate | approval
    tier: Mapped[str] = mapped_column(String(16), default="standard")
    check: Mapped[str | None] = mapped_column(String(40), nullable=True)
    approver: Mapped[str | None] = mapped_column(String(40), nullable=True)
    required: Mapped[bool] = mapped_column(default=True)
    depends_on: Mapped[list] = mapped_column(JSON, default=list)
    owns: Mapped[list] = mapped_column(JSON, default=list)
    instructions: Mapped[str] = mapped_column(Text, default="")
    params: Mapped[dict] = mapped_column(JSON, default=dict)
    status: Mapped[str] = mapped_column(String(16), default="pending")
    attempts: Mapped[int] = mapped_column(Integer, default=0)
    max_attempts: Mapped[int] = mapped_column(Integer, default=2)
    cost_usd: Mapped[float] = mapped_column(Float, default=0.0)
    summary: Mapped[str] = mapped_column(Text, default="")
    started_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    finished_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)


class Event(Base):
    __tablename__ = "events"
    __table_args__ = (UniqueConstraint("run_id", "seq"),)

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    run_id: Mapped[int] = mapped_column(ForeignKey("runs.id"), index=True)
    seq: Mapped[int] = mapped_column(Integer)
    node_key: Mapped[str | None] = mapped_column(String(120), nullable=True)
    level: Mapped[str] = mapped_column(String(10), default="info")
    message: Mapped[str] = mapped_column(Text)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)


class Approval(Base):
    __tablename__ = "approvals"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    run_id: Mapped[int] = mapped_column(ForeignKey("runs.id"), index=True)
    node_key: Mapped[str] = mapped_column(String(120))
    title: Mapped[str] = mapped_column(String(240))
    approver_role: Mapped[str] = mapped_column(String(40))
    status: Mapped[str] = mapped_column(String(20), default="pending")  # pending|approved|changes_requested|rejected
    comment: Mapped[str | None] = mapped_column(Text, nullable=True)
    decided_by: Mapped[str | None] = mapped_column(String(200), nullable=True)
    round: Mapped[int | None] = mapped_column(Integer, nullable=True, default=1)
    evidence: Mapped[dict | None] = mapped_column(JSON, nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    decided_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)


class ApiToken(Base):
    """Personal access token (auth mode `token`). Only the SHA-256 hash is stored."""

    __tablename__ = "api_tokens"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    name: Mapped[str] = mapped_column(String(120))
    subject: Mapped[str] = mapped_column(String(200))  # e.g. the person's email
    roles: Mapped[list] = mapped_column(JSON, default=list)
    token_hash: Mapped[str] = mapped_column(String(64), unique=True, index=True)
    tenant: Mapped[str] = mapped_column(String(40), default="default")
    created_by: Mapped[str] = mapped_column(String(200))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    last_used_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    revoked_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)


class AuditEntry(Base):
    """Append-only, hash-chained audit log (enterprise.md §2)."""

    __tablename__ = "audit_log"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    ts: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    tenant: Mapped[str] = mapped_column(String(40), default="default", index=True)
    actor: Mapped[str] = mapped_column(String(200))
    action: Mapped[str] = mapped_column(String(80))
    target: Mapped[str] = mapped_column(String(200))
    details: Mapped[dict] = mapped_column(JSON, default=dict)
    prev_hash: Mapped[str] = mapped_column(String(64))
    hash: Mapped[str] = mapped_column(String(64))


class RunCommand(Base):
    """Control-plane -> worker command queue (enterprise.md §3)."""

    __tablename__ = "run_commands"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    run_id: Mapped[int] = mapped_column(ForeignKey("runs.id"), index=True)
    action: Mapped[str] = mapped_column(String(16))
    created_by: Mapped[str] = mapped_column(String(200), default="system")
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    claimed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    error: Mapped[str | None] = mapped_column(Text, nullable=True)


class WorkerStatus(Base):
    """What the worker can do right now (harness + cloud readiness). Contains names, never secret values."""

    __tablename__ = "worker_status"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    name: Mapped[str] = mapped_column(String(120), default="worker", index=True)
    data: Mapped[dict] = mapped_column(JSON, default=dict)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)


class LedgerEntry(Base):
    """Append-only, hash-chained change and decision ledger per product (governance.md §3)."""

    __tablename__ = "ledger"
    __table_args__ = (UniqueConstraint("product_path", "seq"),)

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    product_path: Mapped[str] = mapped_column(String(500), index=True)
    product_name: Mapped[str] = mapped_column(String(200), default="")
    tenant: Mapped[str] = mapped_column(String(40), default="default", index=True)
    seq: Mapped[int] = mapped_column(Integer)
    ref: Mapped[str] = mapped_column(String(40))
    kind: Mapped[str] = mapped_column(String(20))  # baseline|change_request|decision|lessons_applied|release|ops
    title: Mapped[str] = mapped_column(String(300))
    status: Mapped[str | None] = mapped_column(String(20), nullable=True)
    detail: Mapped[dict] = mapped_column(JSON, default=dict)
    actor: Mapped[str] = mapped_column(String(200), default="system")
    run_id: Mapped[int | None] = mapped_column(Integer, nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    prev_hash: Mapped[str] = mapped_column(String(64))
    hash: Mapped[str] = mapped_column(String(64))


class Lesson(Base):
    """A lesson learnt, raised automatically from loops and reviews and curated by humans (governance.md §4)."""

    __tablename__ = "lessons"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    ref: Mapped[str] = mapped_column(String(20), default="")
    org_profile: Mapped[str] = mapped_column(String(64), default="default", index=True)
    tenant: Mapped[str] = mapped_column(String(40), default="default", index=True)
    signature: Mapped[str] = mapped_column(String(40), index=True)
    source: Mapped[str] = mapped_column(String(20))  # gate | review | task_loop | manual
    title: Mapped[str] = mapped_column(String(300))
    guidance: Mapped[str] = mapped_column(Text)
    evidence: Mapped[list] = mapped_column(JSON, default=list)
    playbooks: Mapped[list] = mapped_column(JSON, default=list)
    scope: Mapped[dict] = mapped_column(JSON, default=dict)  # {} universal | {"cloud": id} | {"stack": id}
    status: Mapped[str] = mapped_column(String(20), default="proposed")  # proposed | active | retired
    occurrences: Mapped[int] = mapped_column(Integer, default=1)
    times_applied: Mapped[int] = mapped_column(Integer, default=0)
    recurrences: Mapped[int] = mapped_column(Integer, default=0)
    origin_product: Mapped[str] = mapped_column(String(500), default="")
    origin_run_id: Mapped[int | None] = mapped_column(Integer, nullable=True)
    decided_by: Mapped[str | None] = mapped_column(String(200), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)


class Secret(Base):
    """A model or cloud key entered in the portal, sealed to the worker's public key (secrets_store.py)."""

    __tablename__ = "secrets"
    __table_args__ = (UniqueConstraint("tenant", "name"),)

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    tenant: Mapped[str] = mapped_column(String(64), default="default", index=True)
    name: Mapped[str] = mapped_column(String(100))
    ciphertext: Mapped[str] = mapped_column(Text)
    hint: Mapped[str] = mapped_column(String(20), default="set")
    updated_by: Mapped[str] = mapped_column(String(200), default="")
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)


class Tenant(Base):
    """A company sharing this SpecLoom install (tenancy.py). Single-company installs only use 'default'."""

    __tablename__ = "tenants"

    slug: Mapped[str] = mapped_column(String(40), primary_key=True)
    name: Mapped[str] = mapped_column(String(200))
    org_profile: Mapped[str] = mapped_column(String(64), default="default")
    monthly_budget_usd: Mapped[float | None] = mapped_column(Float, nullable=True)
    email_domains: Mapped[list] = mapped_column(JSON, default=list)  # SSO: who belongs to this tenant
    created_by: Mapped[str] = mapped_column(String(200), default="")
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)


class FrameworkProposal(Base):
    """A suggested change to SpecLoom's packs, from freshness checks or run evidence (docs/specs/evolution.md)."""

    __tablename__ = "framework_proposals"
    __table_args__ = (UniqueConstraint("tenant", "signature", name="uq_proposal_signature"),)

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    tenant: Mapped[str] = mapped_column(String(40), default="default", index=True)
    signature: Mapped[str] = mapped_column(String(120))
    kind: Mapped[str] = mapped_column(String(30))  # promote_lesson | absorb_lesson | hot_gate | cr_churn | stale_*
    title: Mapped[str] = mapped_column(String(300))
    rationale: Mapped[str] = mapped_column(Text)
    change: Mapped[str] = mapped_column(Text)  # what to change, ready for a pull request
    targets: Mapped[list] = mapped_column(JSON, default=list)  # pack / playbook paths
    evidence: Mapped[dict] = mapped_column(JSON, default=dict)
    weight: Mapped[float] = mapped_column(Float, default=0.0)  # evidence strength; a rejected one reopens at 2x
    status: Mapped[str] = mapped_column(String(16), default="open")  # open | accepted | rejected | done
    decided_by: Mapped[str | None] = mapped_column(String(200), nullable=True)
    note: Mapped[str | None] = mapped_column(Text, nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)


class IncomingRequest(Base):
    """Every request that reaches SpecLoom, classified before it becomes work (docs/specs/governance.md §Incoming)."""

    __tablename__ = "incoming_requests"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    tenant: Mapped[str] = mapped_column(String(40), default="default", index=True)
    text: Mapped[str] = mapped_column(Text)
    source: Mapped[str] = mapped_column(String(40), default="portal")  # portal | api | email | jira | servicenow …
    kind: Mapped[str] = mapped_column(String(20))  # feature | bug | change | infra | ops | security | question
    door: Mapped[str | None] = mapped_column(String(20), nullable=True)  # new | change | adopt | ops | none
    confidence: Mapped[float] = mapped_column(Float, default=0.0)
    reasons: Mapped[list] = mapped_column(JSON, default=list)
    product_path: Mapped[str | None] = mapped_column(String(500), nullable=True)
    status: Mapped[str] = mapped_column(String(16), default="new")  # new | routed | rejected | answered
    routed_to: Mapped[str | None] = mapped_column(String(80), nullable=True)  # CR ref, run id, ticket
    created_by: Mapped[str] = mapped_column(String(200), default="system")
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)


class IntegrationLink(Base):
    """A SpecLoom item mirrored in an external tool (Jira issue, Azure Boards work item, ServiceNow record)."""

    __tablename__ = "integration_links"
    __table_args__ = (UniqueConstraint("tenant", "system", "local_ref", name="uq_integration_link"),)

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    tenant: Mapped[str] = mapped_column(String(40), default="default", index=True)
    system: Mapped[str] = mapped_column(String(20))  # jira | azure-boards | servicenow
    local_ref: Mapped[str] = mapped_column(String(200))  # e.g. "<product>#CR-004" or "run:12/x.ext-001"
    remote_id: Mapped[str] = mapped_column(String(120))
    url: Mapped[str] = mapped_column(String(500), default="")
    status: Mapped[str] = mapped_column(String(40), default="")
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)


class WebhookSubscription(Base):
    """Outbound webhook: SpecLoom POSTs signed JSON events (HMAC-SHA256) to this URL."""

    __tablename__ = "webhook_subscriptions"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    tenant: Mapped[str] = mapped_column(String(40), default="default", index=True)
    url: Mapped[str] = mapped_column(String(500))
    events: Mapped[list] = mapped_column(JSON, default=list)  # [] = all
    secret_hash: Mapped[str] = mapped_column(String(64))  # sha256 of the signing secret (secret shown once)
    secret_sealed: Mapped[str] = mapped_column(Text, default="")  # the secret, sealed for the worker
    active: Mapped[bool] = mapped_column(default=True)
    created_by: Mapped[str] = mapped_column(String(200), default="system")
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    last_status: Mapped[str | None] = mapped_column(String(80), nullable=True)


class OutboxEvent(Base):
    """Events for webhooks and tool sync, delivered by the worker with retries (at least once)."""

    __tablename__ = "outbox_events"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    tenant: Mapped[str] = mapped_column(String(40), default="default", index=True)
    kind: Mapped[str] = mapped_column(String(60))
    payload: Mapped[dict] = mapped_column(JSON, default=dict)
    attempts: Mapped[int] = mapped_column(Integer, default=0)
    delivered: Mapped[bool] = mapped_column(default=False, index=True)
    last_error: Mapped[str | None] = mapped_column(Text, nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)


class ScimUser(Base):
    """A person provisioned by the identity provider over SCIM (scim.py)."""

    __tablename__ = "scim_users"
    __table_args__ = (UniqueConstraint("tenant", "user_name", name="uq_scim_user"),)

    id: Mapped[str] = mapped_column(String(40), primary_key=True)
    tenant: Mapped[str] = mapped_column(String(40), default="default", index=True)
    user_name: Mapped[str] = mapped_column(String(200), index=True)  # email
    external_id: Mapped[str | None] = mapped_column(String(200), nullable=True)
    display_name: Mapped[str] = mapped_column(String(200), default="")
    active: Mapped[bool] = mapped_column(default=True)
    groups: Mapped[list] = mapped_column(JSON, default=list)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)


class ScimGroup(Base):
    __tablename__ = "scim_groups"

    id: Mapped[str] = mapped_column(String(40), primary_key=True)
    tenant: Mapped[str] = mapped_column(String(40), default="default", index=True)
    display_name: Mapped[str] = mapped_column(String(200))
    members: Mapped[list] = mapped_column(JSON, default=list)  # ScimUser ids


class Delegation(Base):
    """While someone is away, another person may decide approvals for one of their roles (until a date)."""

    __tablename__ = "delegations"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    tenant: Mapped[str] = mapped_column(String(40), default="default", index=True)
    from_subject: Mapped[str] = mapped_column(String(200))
    to_subject: Mapped[str] = mapped_column(String(200), index=True)
    role: Mapped[str] = mapped_column(String(40))
    until: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    reason: Mapped[str] = mapped_column(Text, default="")
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)


class PromptLog(Base):
    """What each agent task was asked and answered, redacted, for audit and reproducibility (redaction.py)."""

    __tablename__ = "prompt_logs"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    tenant: Mapped[str] = mapped_column(String(40), default="default", index=True)
    run_id: Mapped[int] = mapped_column(Integer, index=True)
    node_key: Mapped[str] = mapped_column(String(120))
    loop: Mapped[int] = mapped_column(Integer, default=1)
    harness: Mapped[str] = mapped_column(String(32))
    model: Mapped[str] = mapped_column(String(120), default="")
    prompt_sha256: Mapped[str] = mapped_column(String(64))
    prompt: Mapped[str] = mapped_column(Text)  # redacted
    response: Mapped[str] = mapped_column(Text, default="")  # redacted summary
    redactions: Mapped[dict] = mapped_column(JSON, default=dict)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, index=True)


class AuditCheckpoint(Base):
    """Audit retention: entries up to `through_id` were exported and removed; `last_hash` keeps the chain verifiable."""

    __tablename__ = "audit_checkpoints"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    through_id: Mapped[int] = mapped_column(Integer)
    last_hash: Mapped[str] = mapped_column(String(64))
    removed: Mapped[int] = mapped_column(Integer, default=0)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)


class SiemCursor(Base):
    """How far the audit log has been delivered to the SIEM."""

    __tablename__ = "siem_cursor"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    last_id: Mapped[int] = mapped_column(Integer, default=0)
    last_error: Mapped[str | None] = mapped_column(Text, nullable=True)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
