"""Pydantic models for website locations, CRM accounts, and proposals."""
from __future__ import annotations

from typing import Any, Literal

from pydantic import BaseModel, Field

ProposalCategory = Literal[
    "field_fix",
    "chow_split",
    "reparent",
    "create",
    "duplicate",
    "kettering",
    "missing_from_website",
]

CATEGORY_LABELS = {
    "chow_split": "CHOW Split",
    "reparent": "Re-Parent",
    "field_fix": "Field Fix",
    "create": "Create",
    "duplicate": "Duplicate",
    "kettering": "Kettering 3-Way",
    "missing_from_website": "Missing from Website",
}


class WebsiteLocation(BaseModel):
    slug: str
    source_url: str = ""
    name: str
    address: str
    city: str
    state: str
    zip: str
    care_offerings: list[str] = Field(default_factory=list)
    administrator: str = ""
    phone: str = ""
    in_directory: bool = True


class CRMAccount(BaseModel):
    """Account object as returned by GET /api/v1/accounts (see openapi.json; body schemas unpublished)."""

    account_id: str
    name: str = ""
    parent_id: str = ""
    parent_name: str = ""
    billing_street: str = ""
    billing_city: str = ""
    billing_state: str = ""
    billing_zip: str = ""
    care_type: str = ""
    status: str = ""
    phone: str = ""
    lifetime_revenue: float = 0
    outstanding_ar: float = 0
    chow_current_account: str = ""
    duplicate_of_account: str = ""
    note: str = ""
    created_by_candidate: bool = False
    updated_at: str = ""

    model_config = {"extra": "ignore"}

    @property
    def is_parent_account(self) -> bool:
        return self.name.endswith("(Parent Account)")

    @property
    def is_chow_predecessor(self) -> bool:
        """Retired by a CHOW split: kept only for billing history, so no proposal may target it."""
        return bool(self.chow_current_account.strip())

    @property
    def has_billing(self) -> bool:
        """Any revenue or AR: never mark this account duplicate/Inactive."""
        return self.lifetime_revenue > 0 or self.outstanding_ar > 0


class WriteStep(BaseModel):
    """One CRM write. Placeholders like {{created_account_id}} are filled from earlier step results."""

    step: int
    method: Literal["POST", "PATCH"]
    path: str
    body: dict[str, Any]
    description: str = ""
    capture_id_as: str | None = None
    fallback_body: dict[str, Any] | None = None


class Proposal(BaseModel):
    category: ProposalCategory
    title: str
    website_slug: str = ""
    target_account_ids: list[str] = Field(default_factory=list)
    reason: str
    evidence: dict[str, Any] = Field(default_factory=dict)
    steps: list[WriteStep] = Field(default_factory=list)
    flags: list[str] = Field(default_factory=list)
    fingerprint: str = ""
    logical_key: str = ""


class MatchResult(BaseModel):
    """A website location matched to a CRM account with no change needed."""

    website_slug: str
    website_name: str
    account_id: str
    crm_name: str
    match_basis: str


class MatchOutput(BaseModel):
    proposals: list[Proposal]
    confident_matches: list[MatchResult]
    website_count: int
    crm_count: int
