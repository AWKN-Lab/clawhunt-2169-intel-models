"""Constraint check helpers for S5-INTEL-003 (ClawHunt #2169).

These are the application-level mirrors of the database constraints in
src/models.py and the Alembic migration: the database remains the final
enforcer (a direct SQL insert must fail the same way), while these
helpers let the API layer reject bad input before it reaches the DB.
All data is fictional test data.
"""
from __future__ import annotations

from typing import Optional

from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from src.models import IntelApproval, IntelBrief


def validate_approval_target(
    item_id: Optional[str], brief_id: Optional[str]
) -> None:
    """intel_approvals must fill exactly one of item_id / brief_id.

    Raises ValueError otherwise. Mirrors the CHECK constraint
    ck_approvals_exactly_one_target (acceptance criterion 3).
    """
    filled = [v for v in (item_id, brief_id) if v is not None]
    if len(filled) != 1:
        raise ValueError(
            "intel_approvals must fill exactly one of item_id / brief_id "
            "(got item_id=%r, brief_id=%r)" % (item_id, brief_id)
        )


def validate_approval_create(payload) -> None:
    """Validate an approval payload (dict or ApprovalCreate) target."""
    if isinstance(payload, dict):
        item_id, brief_id = payload.get("item_id"), payload.get("brief_id")
    else:
        item_id, brief_id = payload.item_id, payload.brief_id
    validate_approval_target(
        None if item_id is None else str(item_id),
        None if brief_id is None else str(brief_id),
    )


def check_issue_no_available(
    session: Session, org_id: str, issue_no: str
) -> None:
    """Raise ValueError if issue_no already exists inside this org.

    Mirrors UNIQUE (org_id, issue_no) on intel_briefs
    (acceptance criterion 2). The database constraint is still the
    final enforcer against races.
    """
    existing = (
        session.query(IntelBrief)
        .filter_by(org_id=org_id, issue_no=issue_no)
        .filter(IntelBrief.deleted_at.is_(None))
        .first()
    )
    if existing is not None:
        raise ValueError(
            "issue_no %r already exists in org %s" % (issue_no, org_id)
        )


def create_approval(session: Session, **kwargs) -> IntelApproval:
    """Insert an intel_approvals row after the exactly-one check.

    The DB CHECK constraint re-validates the same rule; a direct SQL
    insert that fills both ids still fails with IntegrityError.
    """
    validate_approval_target(kwargs.get("item_id"), kwargs.get("brief_id"))
    row = IntelApproval(**kwargs)
    session.add(row)
    try:
        session.flush()
    except IntegrityError:
        session.rollback()
        raise
    return row
