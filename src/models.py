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
- Cross-org references (M8, M15): every foreign key is a composite
  (org_id, id) key -- e.g. intel_approvals (org_id, item_id) ->
  intel_check_items (org_id, id). The database itself rejects a
  cross-org reference, including a direct SQL write that bypasses
  the application layer. The referenced tables carry
  UNIQUE (org_id, id) so the composite key has a unique parent.
  The application-layer checks in src/constraints.py
  (validate_reference_org and friends; create_approval /
  create_brief_item / create_alert call them before insert) remain
  as the first line of defence with readable errors. Production
  keeps the same composite keys.
"""
from __future__ import annotations

import uuid
from datetime import datetime, timezone

from sqlalchemy import (
    CheckConstraint,
    ForeignKeyConstraint,
    text,
    Column,
    DateTime,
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
        # M15: unique parent for the composite (org_id, id) foreign keys.
        UniqueConstraint("org_id", "id", name="uq_check_items_org_id"),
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
    CHECK constraint enforces it (acceptance criterion 3). The
    foreign keys are composite (org_id, id) (M15): a reference to a
    record in another org is rejected by the database itself, not
    only by the application-layer check in src/constraints.py (M8).
    """

    __tablename__ = "intel_approvals"
    __table_args__ = (
        ForeignKeyConstraint(
            ("org_id", "item_id"),
            ("intel_check_items.org_id", "intel_check_items.id"),
            name="fk_approvals_org_item",
        ),
        ForeignKeyConstraint(
            ("org_id", "brief_id"),
            ("intel_briefs.org_id", "intel_briefs.id"),
            name="fk_approvals_org_brief",
        ),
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

    item_id = Column(String(36), nullable=True)
    brief_id = Column(String(36), nullable=True)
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
        # M15: unique parent for the composite (org_id, id) foreign keys.
        UniqueConstraint("org_id", "id", name="uq_briefs_org_id"),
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
    """One check item placed in one brief (简报内容行).

    Both references are composite (org_id, id) foreign keys (M15):
    the brief and the check item must belong to the same org as the
    brief-item row, enforced by the database itself.
    """

    __tablename__ = "intel_brief_items"
    __table_args__ = (
        ForeignKeyConstraint(
            ("org_id", "brief_id"),
            ("intel_briefs.org_id", "intel_briefs.id"),
            name="fk_brief_items_org_brief",
        ),
        ForeignKeyConstraint(
            ("org_id", "item_id"),
            ("intel_check_items.org_id", "intel_check_items.id"),
            name="fk_brief_items_org_item",
        ),
        UniqueConstraint("brief_id", "item_id", name="uq_brief_items_brief_item"),
        Index("ix_brief_items_org_id", "org_id"),
        Index("ix_brief_items_brief_id", "brief_id"),
    )

    brief_id = Column(String(36), nullable=False)
    item_id = Column(String(36), nullable=False)
    section = Column(String(64), nullable=True)
    sort_order = Column(Integer, nullable=False, default=0,
                        server_default=text("0"))


class IntelAlert(_Common, Base):
    """One manager reminder for a check item (提醒表).

    The item reference is a composite (org_id, id) foreign key
    (M15): the check item must belong to the same org as the alert,
    enforced by the database itself.
    """

    __tablename__ = "intel_alerts"
    __table_args__ = (
        ForeignKeyConstraint(
            ("org_id", "item_id"),
            ("intel_check_items.org_id", "intel_check_items.id"),
            name="fk_alerts_org_item",
        ),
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

    item_id = Column(String(36), nullable=False)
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
