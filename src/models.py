"""SQLAlchemy 2 models for S5-INTEL-003 (ClawHunt #2169).

Five tables: intel_check_items, intel_approvals, intel_briefs,
intel_brief_items, intel_alerts. Every table carries the platform-wide
common fields: id (UUID), org_id, site_id, created_at, created_by,
updated_at, deleted_at (soft delete).

Design notes (all data is fictional test data):
- Enumerated values are stored as VARCHAR plus an explicit CHECK
  constraint, not as native PostgreSQL ENUMs, so the same DDL runs
  unchanged on the SQLite drill environment and on PostgreSQL 16.
  Production may switch to native PG ENUMs with a follow-up migration;
  see README "Production wiring points".
- UUIDs are stored as 36-character strings (str(uuid4)) for the same
  reason: identical DDL on SQLite and PostgreSQL 16. `alembic check`
  reports zero drift on the SQLite drill database only.
  PostgreSQL 16 has not been run here; see README.
- intel_approvals carries a CHECK constraint that exactly one of
  item_id / brief_id is filled (acceptance criterion 3).
- intel_briefs carries UNIQUE (org_id, issue_no) (acceptance criterion 2).
- intel_brief_items carries UNIQUE (brief_id, item_id).
- Cross-org references: the foreign keys below link IDs only
  (e.g. intel_approvals.item_id -> intel_check_items.id). The database
  layer does NOT check that the referenced row belongs to the same
  org_id as the new row. Cross-org consistency is enforced by the
  application-layer checks in src/constraints.py
  (validate_reference_org and friends; create_approval /
  create_brief_item / create_alert call them before insert) plus the
  UNIQUE constraints. Production may add composite foreign keys
  (org_id, id) or a trigger; see README "Production wiring points".
"""
from __future__ import annotations

import uuid
from datetime import datetime, timezone

from sqlalchemy import (
    CheckConstraint,
    text,
    Column,
    DateTime,
    ForeignKey,
    Index,
    Integer,
    String,
    Text,
    UniqueConstraint,
)
from sqlalchemy.orm import declarative_base

Base = declarative_base()

CHECK_ITEM_FIELDS = (
    "summary_number",
    "summary_date",
    "deadline",
    "publisher",
    "published_at",
    "condition",
)
CHECK_ITEM_RESULTS = ("pending", "ok", "wrong", "fixed")
APPROVAL_ACTIONS = ("approve", "reject")
BRIEF_STATUSES = ("draft", "in_review", "approved", "published", "withdrawn")
ALERT_TYPES = ("same_day_high_relevance",)
ALERT_STATUSES = ("pending", "delivered", "read")


def _uuid() -> str:
    return str(uuid.uuid4())


def _now() -> datetime:
    return datetime.now(timezone.utc)


class _Common:
    """Shared columns for every business table."""

    id = Column(String(36), primary_key=True, default=_uuid)
    org_id = Column(String(36), nullable=False)
    site_id = Column(String(36), nullable=True)
    created_at = Column(DateTime(timezone=True), nullable=False, default=_now)
    created_by = Column(String(36), nullable=True)
    updated_at = Column(
        DateTime(timezone=True), nullable=False, default=_now, onupdate=_now
    )
    deleted_at = Column(DateTime(timezone=True), nullable=True)


class IntelCheckItem(_Common, Base):
    """One checked field of one intel item (核对记录)."""

    __tablename__ = "intel_check_items"
    __table_args__ = (
        CheckConstraint(
            "field IN ('summary_number', 'summary_date', 'deadline',"
            " 'publisher', 'published_at', 'condition')",
            name="ck_check_items_field",
        ),
        CheckConstraint(
            "result IN ('pending', 'ok', 'wrong', 'fixed')",
            name="ck_check_items_result",
        ),
        Index("ix_check_items_org_id", "org_id"),
        Index("ix_check_items_item_id", "item_id"),
    )

    # The intel item being checked (reference to the intel item, which
    # lives outside this work order's five tables).
    item_id = Column(String(36), nullable=False)
    field = Column(String(32), nullable=False)
    highlighted_text = Column(Text, nullable=True)
    source_sentence_idx = Column(Integer, nullable=True)
    source_sentence = Column(Text, nullable=True)
    result = Column(String(16), nullable=False, default="pending",
                      server_default=text("'pending'"))
    checked_by = Column(String(36), nullable=True)
    checked_at = Column(DateTime(timezone=True), nullable=True)


class IntelApproval(_Common, Base):
    """Approval / rejection of one check item or one brief (审批).

    Exactly one of item_id / brief_id must be filled; the database
    CHECK constraint enforces it (acceptance criterion 3). The foreign
    keys link IDs only: whether the referenced row belongs to the same
    org is checked by src/constraints.py before insert (M8), not by
    the database layer.
    """

    __tablename__ = "intel_approvals"
    __table_args__ = (
        CheckConstraint(
            "(item_id IS NULL AND brief_id IS NOT NULL) OR"
            " (item_id IS NOT NULL AND brief_id IS NULL)",
            name="ck_approvals_exactly_one_target",
        ),
        CheckConstraint(
            "action IN ('approve', 'reject')",
            name="ck_approvals_action",
        ),
        Index("ix_approvals_org_id", "org_id"),
        Index("ix_approvals_item_id", "item_id"),
        Index("ix_approvals_brief_id", "brief_id"),
    )

    item_id = Column(String(36), ForeignKey("intel_check_items.id"), nullable=True)
    brief_id = Column(String(36), ForeignKey("intel_briefs.id"), nullable=True)
    action = Column(String(16), nullable=False)
    approver_id = Column(String(36), nullable=False)
    comment = Column(Text, nullable=True)


class IntelBrief(_Common, Base):
    """One weekly intel brief issue (简报期次).

    issue_no (e.g. 2026-W45) is unique inside one org
    (acceptance criterion 2).
    """

    __tablename__ = "intel_briefs"
    __table_args__ = (
        UniqueConstraint("org_id", "issue_no", name="uq_briefs_org_issue_no"),
        CheckConstraint(
            "status IN ('draft', 'in_review', 'approved', 'published',"
            " 'withdrawn')",
            name="ck_briefs_status",
        ),
        Index("ix_briefs_org_id", "org_id"),
    )

    issue_no = Column(String(32), nullable=False)
    week_start = Column(DateTime(timezone=True), nullable=False)
    status = Column(String(16), nullable=False, default="draft",
                      server_default=text("'draft'"))
    compiled_at = Column(DateTime(timezone=True), nullable=True)
    approved_by = Column(String(36), nullable=True)
    approved_at = Column(DateTime(timezone=True), nullable=True)


class IntelBriefItem(_Common, Base):
    """One check item placed in one brief (简报内容行)."""

    __tablename__ = "intel_brief_items"
    __table_args__ = (
        UniqueConstraint("brief_id", "item_id", name="uq_brief_items_brief_item"),
        Index("ix_brief_items_org_id", "org_id"),
        Index("ix_brief_items_brief_id", "brief_id"),
    )

    brief_id = Column(String(36), ForeignKey("intel_briefs.id"), nullable=False)
    item_id = Column(String(36), ForeignKey("intel_check_items.id"), nullable=False)
    section = Column(String(64), nullable=True)
    sort_order = Column(Integer, nullable=False, default=0,
                        server_default=text("0"))


class IntelAlert(_Common, Base):
    """One manager reminder for a check item (提醒表)."""

    __tablename__ = "intel_alerts"
    __table_args__ = (
        CheckConstraint(
            "alert_type IN ('same_day_high_relevance')",
            name="ck_alerts_alert_type",
        ),
        CheckConstraint(
            "status IN ('pending', 'delivered', 'read')",
            name="ck_alerts_status",
        ),
        Index("ix_alerts_org_id", "org_id"),
        Index("ix_alerts_item_id", "item_id"),
        Index("ix_alerts_manager_id", "manager_id"),
    )

    item_id = Column(String(36), ForeignKey("intel_check_items.id"), nullable=False)
    manager_id = Column(String(36), nullable=False)
    alert_type = Column(String(64), nullable=False)
    status = Column(String(16), nullable=False, default="pending",
                      server_default=text("'pending'"))
    delivered_at = Column(DateTime(timezone=True), nullable=True)


TABLES = (
    IntelCheckItem.__tablename__,
    IntelApproval.__tablename__,
    IntelBrief.__tablename__,
    IntelBriefItem.__tablename__,
    IntelAlert.__tablename__,
)
