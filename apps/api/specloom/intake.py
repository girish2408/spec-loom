"""Intake models for the three doors, plus the clarify review ("ask, don't guess")."""

from __future__ import annotations

import re
from typing import Literal

from pydantic import BaseModel, Field, field_validator, model_validator

Door = Literal["new", "change", "adopt"]
Platform = Literal["web", "ios", "android", "api", "desktop"]
Autonomy = Literal["L0", "L1", "L2", "L3"]
DeployTarget = Literal["local", "railway", "azure", "aws", "gcp", "aks", "eks", "gke", "cloudrun", "aca", "openshift",
                       "serverless-aws", "serverless-azure", "serverless-gcp"]
Cloud = Literal["railway", "azure", "aws", "gcp"]

_GIT_URL = re.compile(r"^(https://|git@)[\w.@:/\-~]+(\.git)?/?$")


PRACTICE_OPTIONS = {"public", "pwa", "offline", "events", "ai", "gitops", "multi-tenant", "pii", "payments", "rtl",
                    "feature-flags", "chaos", "graphql", "grpc"}


class Intake(BaseModel):
    door: Door
    name: str = Field(min_length=2, max_length=120)
    description: str = Field(default="", max_length=8000)
    platforms: list[Platform] = Field(default_factory=lambda: list[Platform](["web", "api"]))
    features: list[str] = Field(default_factory=list)
    stack: str = "standard"
    guardrails: str = "default-secure"
    org_profile: str = "default"
    autonomy: Autonomy = "L2"
    harness: str = "simulated"
    budget_usd: float = Field(default=300.0, gt=0, le=100000)
    max_parallel: int | None = Field(default=None, ge=1, le=32)

    # Deployment + the requester's own rules (product-spec §8)
    deploy_target: DeployTarget = "local"
    region: str | None = Field(default=None, max_length=40, pattern=r"^[a-z0-9-]+$")
    guidelines_text: str = Field(default="", max_length=60000)
    guidelines_name: str | None = Field(default=None, max_length=200)
    # Cloud decided later (portability.md): run here now, keep the architecture portable across the candidates
    cloud_decision: Literal["decided", "deferred"] = "decided"
    cloud_candidates: list[Cloud] = Field(default_factory=list)

    # Door B — change request
    target_product: str | None = None  # product folder name inside the workspace, or a Git URL
    change_type: Literal["bug", "feature", "replatform", "modernize"] | None = None  # replatform = move cloud
    modernize_to: Literal["java21", "angular", "dotnet8"] | None = None  # modernisation playbook (change_type)
    deliver_as: Literal["merge", "pull_request"] | None = None  # default: pull request for a Git URL target
    programme: str | None = Field(default=None, max_length=80, pattern=r"^[a-z0-9-]+$")  # multi-repo programme
    # things another team must provide before release (waits.py): [{ask_id, title, owner, asks: [{id, ask, check}]}]
    external_dependencies: list[dict] = Field(default_factory=list, max_length=20)
    human_lanes: list[str] = Field(default_factory=list)  # lanes built by people, not agents (hybrid delivery)
    cost_center: str | None = Field(default=None, max_length=60)  # chargeback (GET /chargeback)
    # turns on optional practice rules (practices.md): public, pwa, offline, events, ai, gitops, multi-tenant, pii,
    # payments, feature-flags, chaos
    practice_options: list[str] = Field(default_factory=list, max_length=20)
    # A system to learn from (docs/specs/reference.md): your own or your client's live app and/or screenshots. The
    # Study step records only what a visitor can see; the spec is drafted from it; a visual check compares the build.
    reference_urls: list[str] = Field(default_factory=list, max_length=5)
    reference_images: str | None = Field(default=None, max_length=120, pattern=r"^[A-Za-z0-9][A-Za-z0-9._-]*$")
    reference_permission: bool = False  # "we own this system or have written permission to study it"
    reference_check: Literal["enforce", "report"] = "enforce"
    affected_lanes: list[str] = Field(default_factory=list)
    cr_ref: str | None = Field(default=None, pattern=r"^CR-\d{3,}$")  # a raised change request this run delivers

    # Door C — adopt existing app
    source_path: str | None = None  # folder name under the sources root
    source_git_url: str | None = None
    adopt_mode: Literal["migrate", "in_place"] = "migrate"  # in_place: reverse-spec + characterize, no rebuild

    @field_validator("features")
    @classmethod
    def _clean_features(cls, value: list[str]) -> list[str]:
        cleaned = [f.strip(" -•\t") for f in value if f and f.strip(" -•\t")]
        if len(cleaned) > 60:
            raise ValueError("At most 60 features per run; split the product into releases")
        return cleaned

    @field_validator("reference_urls")
    @classmethod
    def _clean_reference(cls, value: list[str]) -> list[str]:
        out = []
        for url in value:
            url = url.strip()
            if not re.match(r"^https?://[^\s/$.?#][^\s]*$", url, re.I):
                raise ValueError(f"Reference '{url[:80]}' is not an http(s) address")
            out.append(url)
        return out

    @field_validator("practice_options")
    @classmethod
    def _clean_options(cls, value: list[str]) -> list[str]:
        bad = [v for v in value if v not in PRACTICE_OPTIONS or v == "reference"]
        if bad:
            raise ValueError(f"Unknown practice options {bad}; choose from {', '.join(sorted(PRACTICE_OPTIONS))}")
        return sorted(set(value))

    @model_validator(mode="after")
    def _reference_needs_permission(self) -> Intake:
        if (self.reference_urls or self.reference_images) and not self.reference_permission:
            raise ValueError("Confirm that you own the reference system or have permission to study it "
                             "(reference_permission). SpecLoom does not recreate other people's products.")
        return self

    @model_validator(mode="after")
    def _door_rules(self) -> Intake:
        if self.door == "new":
            if len(self.description.strip()) < 20:
                raise ValueError("Describe the idea in at least 20 characters")
            if not self.platforms:
                raise ValueError("Pick at least one platform")
        elif self.door == "change":
            if not self.target_product:
                raise ValueError("Choose the product to change")
            if not self.change_type:
                raise ValueError("Say whether this is a bug, a feature or a move to cloud")
            if self.change_type == "replatform" and self.deploy_target == "local":
                raise ValueError("Moving to cloud needs a cloud: pick Azure, AWS, Google Cloud or Railway")
            if self.cloud_decision == "deferred":
                raise ValueError("'Decide the cloud later' is set when the product is created, not on a change")
            if len(self.description.strip()) < 10:
                raise ValueError("Describe the change in at least 10 characters")
        elif self.door == "adopt":
            if not (self.source_path or self.source_git_url):
                raise ValueError("Give the existing app as a folder or a Git URL")
            if self.source_git_url and not _GIT_URL.match(self.source_git_url):
                raise ValueError("Git URL must start with https:// or git@")
        if self.cloud_decision == "deferred" and self.deploy_target != "local":
            raise ValueError("While the cloud is decided later, the product runs on this computer (deploy target local)")
        if self.target_product and self.target_product.startswith(("https://", "git@")):
            if not _GIT_URL.match(self.target_product):
                raise ValueError("Target Git URL is not valid")
        elif self.target_product and not re.fullmatch(r"[\w.\-]+", self.target_product):
            raise ValueError("Target product must be a folder name in the workspace or a Git URL")
        if self.source_path and not re.fullmatch(r"[\w.\- /]+", self.source_path):
            raise ValueError("Source folder contains unsupported characters")
        return self


def slugify(text: str) -> str:
    slug = re.sub(r"[^a-z0-9]+", "-", text.lower()).strip("-")
    return slug[:60] or "product"


_TOPICS: list[tuple[str, list[str], str, str]] = [
    (
        "auth",
        ["login", "sign in", "signin", "account", "auth", "user", "password", "sso"],
        "How do users sign in (email + password, phone OTP, company SSO)?",
        "Email + password with optional OIDC SSO",
    ),
    (
        "payments",
        ["pay", "payment", "checkout", "subscription", "invoice", "billing"],
        "Which payment provider should be used?",
        "Stripe, test mode only until approved",
    ),
    (
        "data",
        ["patient", "health", "bank", "salary", "personal", "pii", "medical", "customer data"],
        "Where must personal data be stored (data residency)?",
        "Region set by the guardrail pack; PII encrypted at rest",
    ),
    (
        "notifications",
        ["whatsapp", "sms", "email", "notify", "notification", "reminder", "push"],
        "Which channels send notifications, and through which provider?",
        "Email via SMTP adapter; other channels behind an interface with a fake provider",
    ),
    (
        "languages",
        ["arabic", "rtl", "multilingual", "language", "translation"],
        "Which languages and text directions must the UI support?",
        "English + Arabic (RTL)",
    ),
]


def review(intake: Intake) -> dict[str, list[dict[str, str]]]:
    """Return clarify questions with the default that will be assumed if left unanswered."""
    questions: list[dict[str, str]] = []
    if not intake.guidelines_text.strip():
        questions.append(
            {
                "topic": "guidelines",
                "question": "No infra/security guidelines were given. Use the Org Profile's default guardrail pack?",
                "assumption": "Yes — the default pack applies (OWASP ASVS L1, secrets in a vault, no public databases)",
            }
        )
    if not intake.region and intake.deploy_target != "local":
        questions.append(
            {
                "topic": "region",
                "question": f"Which {intake.deploy_target.upper()} region should host the product?",
                "assumption": "The first region your guidelines allow, else the cloud pack's default",
            }
        )
    text = f"{intake.name} {intake.description} {' '.join(intake.features)}".lower()
    if intake.door == "new":
        if not intake.features:
            questions.append(
                {
                    "topic": "features",
                    "question": "List the main features (one per line) so the build can run in parallel per feature.",
                    "assumption": "The PRD step derives 5–8 features from the description",
                }
            )
        for topic, keywords, question, assumption in _TOPICS:
            if any(k in text for k in keywords):
                questions.append({"topic": topic, "question": question, "assumption": assumption})
        if {"ios", "android"} & set(intake.platforms) and "api" not in intake.platforms:
            questions.append(
                {
                    "topic": "backend",
                    "question": "Mobile apps need a backend. Should SpecLoom build one?",
                    "assumption": "Yes — a backend API lane is added automatically",
                }
            )
    elif intake.door == "change":
        if not intake.affected_lanes:
            questions.append(
                {
                    "topic": "impact",
                    "question": "Which parts are affected (backend, web, mobile)?",
                    "assumption": "Impact analysis decides; all lanes are re-tested",
                }
            )
        if intake.change_type == "bug":
            questions.append(
                {
                    "topic": "merge",
                    "question": "Small bugs merge automatically when the full test suite passes. OK?",
                    "assumption": "Yes — auto-merge on green",
                }
            )
    else:
        questions.append(
            {
                "topic": "behaviour",
                "question": "Are there behaviours of the current app that must NOT be kept?",
                "assumption": "All current behaviour is kept and locked by characterization tests",
            }
        )
    return {"questions": questions}
