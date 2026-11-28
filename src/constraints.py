"""Constraint check helpers for S5-INTEL-003 (ClawHunt #2169).

These are the application-level mirrors of the database constraints in
src/models.py and the Alembic migration: the database remains the final
enforcer (a direct SQL insert must fail the same way), while these
helpers let the API layer reject bad input before it reaches the DB.
All data is fictional test data.

Database-layer status (M8, honest wording -- do not overclaim):
the foreign keys in src/models.py link IDs only
(e.g. intel_approvals.item_id -> intel_check_items.id,
intel_brief_items.brief_id -> intel_briefs.id,
intel_alerts.item_id -> intel_check_items.id). The database layer
does NOT check that a referenced row belongs to the same org_id as
the row being inserted. Cross-org consistency is enforced here, in
the application layer: validate_reference_org (and the
validate_*_org wrappers) compare the referenced row's org_id with
the new row's org_id before insert and refuse a mismatch, and the
create_* helpers call them before writing. The UNIQUE constraints
(org_id, issue_no) and (brief_id, item_id) are database-enforced.
Production may add composite foreign keys (org_id, id) or a trigger
so the database enforces cross-org consistency too; see README.
"""
from __future__ import annotations

from typing import Optional

from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from src.models import (
    IntelAlert,
    IntelApproval,
    IntelBrief,
    IntelBriefItem,
    IntelCheckItem,
)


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


# ------------------------------------------------------- cross-org (M8)
def validate_reference_org(session: Session, org_id: str, model,
                           record_id: str, label: str) -> None:
    """Require the referenced record to exist in the same org.

    Raises ValueError if the record does not exist, or if its org_id
    differs from org_id. This is the single application-layer guard
    for every cross-table reference in this work order (M8): the
    foreign keys link IDs only, so without this check an approval in
    org A could point at a brief in org B. Callers must run this
    before insert; the create_* helpers below do.
    """
    row = session.get(model, str(record_id))
    if row is None:
        raise ValueError("%s %s not found" % (label, record_id))
    if row.org_id != org_id:
        raise ValueError(
            "%s %s belongs to org %s, not org %s; cross-org reference refused"
            % (label, record_id, row.org_id, org_id)
        )


def validate_approval_org(session: Session, org_id: str,
                          item_id: Optional[str] = None,
                          brief_id: Optional[str] = None) -> None:
    """Cross-org guard for intel_approvals (M8).

    The filled target (item_id or brief_id, exactly one -- see
    validate_approval_target) must point at a record in the same org
    as the approval. Raises ValueError on a missing record or an
    org mismatch.
    """
    if item_id is not None:
        validate_reference_org(session, org_id, IntelCheckItem,
                               str(item_id), "intel_check_items")
    if brief_id is not None:
        validate_reference_org(session, org_id, IntelBrief,
                               str(brief_id), "intel_briefs")


def validate_brief_item_org(session: Session, org_id: str,
                            brief_id: str, item_id: str) -> None:
    """Cross-org guard for intel_brief_items (M8).

    Both the brief and the check item must belong to the same org as
    the brief-item row. Raises ValueError on a missing record or an
    org mismatch.
    """
    validate_reference_org(session, org_id, IntelBrief,
                           str(brief_id), "intel_briefs")
    validate_reference_org(session, org_id, IntelCheckItem,
                           str(item_id), "intel_check_items")


def validate_alert_org(session: Session, org_id: str,
                       item_id: str) -> None:
    """Cross-org guard for intel_alerts (M8).

    The referenced check item must belong to the same org as the
    alert. Raises ValueError on a missing record or an org mismatch.
    """
    validate_reference_org(session, org_id, IntelCheckItem,
                           str(item_id), "intel_check_items")


def create_approval(session: Session, **kwargs) -> IntelApproval:
    """Insert an intel_approvals row after the exactly-one check.

    Runs validate_approval_target (exactly one of item_id / brief_id)
    and validate_approval_org (the target lives in the same org) before
    insert. The DB CHECK constraint re-validates the exactly-one rule;
    a direct SQL insert that fills both ids still fails with
    IntegrityError. A direct SQL insert that points across orgs is
    NOT rejected by the database (foreign keys link IDs only); the
    API layer must call this helper or validate_approval_org first.
    """
    validate_approval_target(kwargs.get("item_id"), kwargs.get("brief_id"))
    validate_approval_org(session, kwargs.get("org_id"),
                          kwargs.get("item_id"), kwargs.get("brief_id"))
    row = IntelApproval(**kwargs)
    session.add(row)
    try:
        session.flush()
    except IntegrityError:
        session.rollback()
        raise
    return row


def create_brief_item(session: Session, **kwargs) -> IntelBriefItem:
    """Insert an intel_brief_items row after the cross-org check (M8).

    Both the brief and the check item must belong to the same org as
    the new row; otherwise ValueError. The DB UNIQUE (brief_id,
    item_id) constraint re-validates the pair; a direct SQL insert
    that points across orgs is NOT rejected by the database, so the
    API layer must call this helper or validate_brief_item_org first.
    """
    validate_brief_item_org(session, kwargs.get("org_id"),
                            kwargs.get("brief_id"), kwargs.get("item_id"))
    row = IntelBriefItem(**kwargs)
    session.add(row)
    try:
        session.flush()
    except IntegrityError:
        session.rollback()
        raise
    return row


def create_alert(session: Session, **kwargs) -> IntelAlert:
    """Insert an intel_alerts row after the cross-org check (M8).

    The referenced check item must belong to the same org as the new
    alert; otherwise ValueError. A direct SQL insert that points
    across orgs is NOT rejected by the database (foreign keys link
    IDs only), so the API layer must call this helper or
    validate_alert_org first.
    """
    validate_alert_org(session, kwargs.get("org_id"),
                       kwargs.get("item_id"))
    row = IntelAlert(**kwargs)
    session.add(row)
    try:
        session.flush()
    except IntegrityError:
        session.rollback()
        raise
    return row
