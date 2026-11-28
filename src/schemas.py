"""Pydantic schemas for S5-INTEL-003 (ClawHunt #2169).

Mirrors src/models.py. All data is fictional test data.
"""
from __future__ import annotations

from datetime import datetime
from typing import Literal, Optional
from uuid import UUID

from pydantic import BaseModel, ConfigDict, model_validator

CheckItemField = Literal[
    "summary_number",
    "summary_date",
    "deadline",
    "publisher",
    "published_at",
    "condition",
]
CheckItemResult = Literal["pending", "ok", "wrong", "fixed"]
ApprovalAction = Literal["approve", "reject"]
BriefStatus = Literal["draft", "in_review", "approved", "published", "withdrawn"]
AlertType = Literal["same_day_high_relevance"]
AlertStatus = Literal["pending", "delivered", "read"]


class CommonFields(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    org_id: UUID
    site_id: Optional[UUID] = None
    created_at: datetime
    created_by: Optional[UUID] = None
    updated_at: datetime
    deleted_at: Optional[datetime] = None


class CheckItemCreate(BaseModel):
    org_id: UUID
    site_id: Optional[UUID] = None
    item_id: UUID
    field: CheckItemField
    highlighted_text: Optional[str] = None
    source_sentence_idx: Optional[int] = None
    source_sentence: Optional[str] = None
    result: CheckItemResult = "pending"
    checked_by: Optional[UUID] = None
    checked_at: Optional[datetime] = None


class CheckItemRead(CheckItemCreate, CommonFields):
    pass


class ApprovalCreate(BaseModel):
    org_id: UUID
    site_id: Optional[UUID] = None
    item_id: Optional[UUID] = None
    brief_id: Optional[UUID] = None
    action: ApprovalAction
    approver_id: UUID
    comment: Optional[str] = None

    @model_validator(mode="after")
    def exactly_one_target(self):
        filled = [v for v in (self.item_id, self.brief_id) if v is not None]
        if len(filled) != 1:
            raise ValueError(
                "intel_approvals must fill exactly one of item_id / brief_id"
            )
        return self


class ApprovalRead(ApprovalCreate, CommonFields):
    pass


class BriefCreate(BaseModel):
    org_id: UUID
    site_id: Optional[UUID] = None
    issue_no: str
    week_start: datetime
    status: BriefStatus = "draft"
    compiled_at: Optional[datetime] = None
    approved_by: Optional[UUID] = None
    approved_at: Optional[datetime] = None


class BriefRead(BriefCreate, CommonFields):
    pass


class BriefItemCreate(BaseModel):
    org_id: UUID
    site_id: Optional[UUID] = None
    brief_id: UUID
    item_id: UUID
    section: Optional[str] = None
    sort_order: int = 0


class BriefItemRead(BriefItemCreate, CommonFields):
    pass


class AlertCreate(BaseModel):
    org_id: UUID
    site_id: Optional[UUID] = None
    item_id: UUID
    manager_id: UUID
    alert_type: AlertType
    status: AlertStatus = "pending"
    delivered_at: Optional[datetime] = None


class AlertRead(AlertCreate, CommonFields):
    pass
