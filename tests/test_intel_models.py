"""Tests for S5-INTEL-003 (ClawHunt #2169): intel models and migration.

Acceptance criteria (platform verbatim, see 2169-ac.txt):
  AC1: upgrade / downgrade 可逆，alembic check 零漂移
  AC2: 同一 org 内重复的 issue_no 被拒绝（有测试）
  AC3: intel_approvals 同时填写 item_id 与 brief_id 时写入失败（有测试）

All data is fictional test data (org-fict-001, 2026-W45, made-up UUIDs).
The drill database is a temporary SQLite file; the same migration file
targets PostgreSQL 16 but was not run on it here (see README).
"""
from __future__ import annotations

import os
import subprocess
import sys
import uuid
from datetime import datetime, timezone
from pathlib import Path

import pytest
from sqlalchemy import create_engine, inspect, text
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

ROOT = Path(__file__).resolve().parents[1]

from src import migration as mig  # noqa: E402
from src.constraints import (  # noqa: E402
    check_issue_no_available,
    create_alert,
    create_approval,
    create_brief_item,
    validate_alert_org,
    validate_approval_org,
    validate_approval_target,
    validate_brief_item_org,
    validate_reference_org,
)
from src.models import (  # noqa: E402
    TABLES,
    IntelAlert,
    IntelApproval,
    IntelBrief,
    IntelBriefItem,
    IntelCheckItem,
)
from src.schemas import (  # noqa: E402
    AlertCreate,
    ApprovalCreate,
    BriefCreate,
    CheckItemCreate,
)

ORG_A = "11111111-1111-4111-8111-111111111111"
ORG_B = "22222222-2222-4222-8222-222222222222"
SITE = "33333333-3333-4333-8333-333333333333"


def _uid() -> str:
    return str(uuid.uuid4())


def _week() -> datetime:
    return datetime(2026, 11, 2, tzinfo=timezone.utc)


@pytest.fixture()
def session():
    engine = create_engine("sqlite:///:memory:")
    # Foreign keys are off by default in SQLite: enable them on every
    # connection, so the composite (org_id, id) foreign keys (M15)
    # are actually enforced in every test, not only on one pooled
    # connection.
    from sqlalchemy import event

    @event.listens_for(engine, "connect")
    def _fk_on(dbapi_conn, _record):
        cursor = dbapi_conn.cursor()
        cursor.execute("PRAGMA foreign_keys=ON")
        cursor.close()

    from src.models import Base

    Base.metadata.create_all(engine)
    with Session(engine) as sess:
        yield sess
    engine.dispose()


def make_item(session, org=ORG_A, **kw):
    row = IntelCheckItem(
        org_id=org,
        site_id=SITE,
        item_id=kw.pop("item_id", _uid()),
        field=kw.pop("field", "summary_number"),
        highlighted_text=kw.pop("highlighted_text", "fictional highlight"),
        source_sentence_idx=kw.pop("source_sentence_idx", 0),
        source_sentence=kw.pop("source_sentence", "fictional source sentence"),
        result=kw.pop("result", "pending"),
        **kw,
    )
    session.add(row)
    session.flush()
    return row


def make_brief(session, org=ORG_A, issue_no="2026-W45", **kw):
    row = IntelBrief(
        org_id=org,
        site_id=SITE,
        issue_no=issue_no,
        week_start=kw.pop("week_start", _week()),
        status=kw.pop("status", "draft"),
        **kw,
    )
    session.add(row)
    session.flush()
    return row


# ---------------------------------------------------------------- AC1
def test_ac1_upgrade_downgrade_reversible_and_zero_drift(tmp_path):
    """AC1: upgrade / downgrade 可逆，alembic check 零漂移."""
    db_file = tmp_path / "ac1.db"
    db_url = "sqlite:///%s" % db_file
    env = dict(os.environ, INTEL_MODELS_DATABASE_URL=db_url)
    run = lambda *args: subprocess.run(
        [sys.executable, "-m", "alembic", *args],
        cwd=ROOT, env=env, capture_output=True, text=True, timeout=120,
    )

    up = run("upgrade", "head")
    assert up.returncode == 0, up.stderr
    assert mig.current_revision(db_url) == "0001_create_intel_tables"
    engine = create_engine(db_url)
    names = set(inspect(engine).get_table_names())
    assert set(TABLES) <= names, names
    engine.dispose()

    check = run("check")
    assert check.returncode == 0, check.stdout + check.stderr
    assert "No new upgrade operations detected" in check.stdout

    down = run("downgrade", "base")
    assert down.returncode == 0, down.stderr
    assert mig.current_revision(db_url) is None
    engine = create_engine(db_url)
    names = set(inspect(engine).get_table_names())
    assert not (set(TABLES) & names), names
    engine.dispose()

    up2 = run("upgrade", "head")
    assert up2.returncode == 0, up2.stderr
    assert mig.current_revision(db_url) == "0001_create_intel_tables"
    assert mig.check_zero_drift(db_url) == []


def test_ac1_migration_helper_functions_agree(tmp_path):
    db_url = "sqlite:///%s" % (tmp_path / "helper.db")
    mig.upgrade(db_url)
    assert mig.current_revision(db_url) == "0001_create_intel_tables"
    assert mig.check_zero_drift(db_url) == []
    mig.downgrade(db_url)
    assert mig.current_revision(db_url) is None
    mig.upgrade(db_url)
    assert mig.check_zero_drift(db_url) == []


# ---------------------------------------------------------------- AC2
def test_ac2_duplicate_issue_no_same_org_rejected(session):
    """AC2: 同一 org 内重复的 issue_no 被拒绝（有测试）."""
    make_brief(session, issue_no="2026-W45")
    session.commit()
    with pytest.raises(IntegrityError):
        make_brief(session, issue_no="2026-W45")
        session.commit()
    session.rollback()


def test_ac2_same_issue_no_different_org_allowed(session):
    make_brief(session, org=ORG_A, issue_no="2026-W45")
    make_brief(session, org=ORG_B, issue_no="2026-W45")
    session.commit()
    count = session.query(IntelBrief).filter_by(issue_no="2026-W45").count()
    assert count == 2


def test_ac2_different_issue_no_same_org_allowed(session):
    make_brief(session, issue_no="2026-W45")
    make_brief(session, issue_no="2026-W46")
    session.commit()
    assert session.query(IntelBrief).count() == 2


def test_ac2_helper_check_issue_no_available(session):
    make_brief(session, issue_no="2026-W45")
    session.commit()
    with pytest.raises(ValueError, match="already exists"):
        check_issue_no_available(session, ORG_A, "2026-W45")
    check_issue_no_available(session, ORG_A, "2026-W46")
    check_issue_no_available(session, ORG_B, "2026-W45")


# ---------------------------------------------------------------- AC3
def test_ac3_approval_with_both_ids_rejected(session):
    """AC3: intel_approvals 同时填写 item_id 与 brief_id 时写入失败."""
    item = make_item(session)
    brief = make_brief(session)
    session.commit()
    with pytest.raises(IntegrityError):
        row = IntelApproval(
            org_id=ORG_A, site_id=SITE, item_id=item.id, brief_id=brief.id,
            action="approve", approver_id=_uid(),
        )
        session.add(row)
        session.flush()
    session.rollback()


def test_ac3_approval_with_neither_id_rejected(session):
    with pytest.raises(IntegrityError):
        row = IntelApproval(
            org_id=ORG_A, site_id=SITE, item_id=None, brief_id=None,
            action="approve", approver_id=_uid(),
        )
        session.add(row)
        session.flush()
    session.rollback()


def test_ac3_approval_with_only_item_id_allowed(session):
    item = make_item(session)
    session.commit()
    row = IntelApproval(
        org_id=ORG_A, site_id=SITE, item_id=item.id, brief_id=None,
        action="approve", approver_id=_uid(), comment="fictional ok",
    )
    session.add(row)
    session.commit()
    assert row.id is not None


def test_ac3_approval_with_only_brief_id_allowed(session):
    brief = make_brief(session)
    session.commit()
    row = IntelApproval(
        org_id=ORG_A, site_id=SITE, item_id=None, brief_id=brief.id,
        action="reject", approver_id=_uid(), comment="fictional reject",
    )
    session.add(row)
    session.commit()
    assert row.id is not None


def test_ac3_helper_validate_approval_target():
    validate_approval_target(_uid(), None)
    validate_approval_target(None, _uid())
    with pytest.raises(ValueError, match="exactly one"):
        validate_approval_target(_uid(), _uid())
    with pytest.raises(ValueError, match="exactly one"):
        validate_approval_target(None, None)


def test_ac3_helper_create_approval_rejects_both(session):
    item = make_item(session)
    brief = make_brief(session)
    session.commit()
    with pytest.raises(ValueError, match="exactly one"):
        create_approval(session, org_id=ORG_A, item_id=item.id,
                        brief_id=brief.id, action="approve",
                        approver_id=_uid())
    row = create_approval(session, org_id=ORG_A, item_id=item.id,
                          brief_id=None, action="approve",
                          approver_id=_uid())
    assert row.id is not None


def test_ac3_direct_sql_both_ids_rejected(session):
    """The DB CHECK (not just the ORM helper) must reject both ids."""
    item = make_item(session)
    brief = make_brief(session)
    session.commit()
    with pytest.raises(IntegrityError):
        session.execute(
            text(
                "INSERT INTO intel_approvals (id, org_id, created_at,"
                " updated_at, item_id, brief_id, action, approver_id)"
                " VALUES (:id, :org, :now, :now, :item, :brief,"
                " 'approve', :approver)"
            ),
            {"id": _uid(), "org": ORG_A,
             "now": datetime.now(timezone.utc), "item": item.id,
             "brief": brief.id, "approver": _uid()},
        )
        session.flush()
    session.rollback()


# ------------------------------------------- cross-org references (M8)
# The application-layer checks in src/constraints.py refuse a
# cross-org reference before insert with a readable error; the
# composite (org_id, id) foreign keys (M15) enforce the same rule at
# the database layer, so even a direct SQL write is rejected. These
# tests prove the application-layer refusal (and that same-org
# references pass); the M15 tests below prove the database refusal.
def test_m8_approval_cross_org_item_rejected(session):
    """M8: an org-A approval pointing at an org-B check item is refused."""
    item_b = make_item(session, org=ORG_B)
    session.commit()
    with pytest.raises(ValueError, match="cross-org reference refused"):
        validate_approval_org(session, ORG_A, item_id=item_b.id)
    with pytest.raises(ValueError, match="cross-org reference refused"):
        create_approval(session, org_id=ORG_A, item_id=item_b.id,
                        brief_id=None, action="approve",
                        approver_id=_uid())


def test_m8_approval_cross_org_brief_rejected(session):
    """M8: an org-A approval pointing at an org-B brief is refused."""
    brief_b = make_brief(session, org=ORG_B)
    session.commit()
    with pytest.raises(ValueError, match="cross-org reference refused"):
        validate_approval_org(session, ORG_A, brief_id=brief_b.id)
    with pytest.raises(ValueError, match="cross-org reference refused"):
        create_approval(session, org_id=ORG_A, item_id=None,
                        brief_id=brief_b.id, action="approve",
                        approver_id=_uid())


def test_m8_approval_same_org_allowed(session):
    """M8 control: an org-A approval pointing at org-A records passes."""
    item = make_item(session, org=ORG_A)
    brief = make_brief(session, org=ORG_A)
    session.commit()
    validate_approval_org(session, ORG_A, item_id=item.id)
    validate_approval_org(session, ORG_A, brief_id=brief.id)
    row = create_approval(session, org_id=ORG_A, item_id=item.id,
                          brief_id=None, action="approve",
                          approver_id=_uid())
    assert row.id is not None


def test_m8_brief_item_cross_org_brief_rejected(session):
    """M8: an org-A brief item pointing at an org-B brief is refused."""
    item = make_item(session, org=ORG_A)
    brief_b = make_brief(session, org=ORG_B)
    session.commit()
    with pytest.raises(ValueError, match="cross-org reference refused"):
        validate_brief_item_org(session, ORG_A, brief_b.id, item.id)
    with pytest.raises(ValueError, match="cross-org reference refused"):
        create_brief_item(session, org_id=ORG_A, brief_id=brief_b.id,
                          item_id=item.id, section="headlines",
                          sort_order=1)


def test_m8_brief_item_cross_org_item_rejected(session):
    """M8: an org-A brief item pointing at an org-B check item is refused."""
    item_b = make_item(session, org=ORG_B)
    brief = make_brief(session, org=ORG_A)
    session.commit()
    with pytest.raises(ValueError, match="cross-org reference refused"):
        validate_brief_item_org(session, ORG_A, brief.id, item_b.id)
    with pytest.raises(ValueError, match="cross-org reference refused"):
        create_brief_item(session, org_id=ORG_A, brief_id=brief.id,
                          item_id=item_b.id, section="headlines",
                          sort_order=1)


def test_m8_brief_item_same_org_allowed(session):
    """M8 control: an org-A brief item pointing at org-A records passes."""
    item = make_item(session, org=ORG_A)
    brief = make_brief(session, org=ORG_A)
    session.commit()
    validate_brief_item_org(session, ORG_A, brief.id, item.id)
    row = create_brief_item(session, org_id=ORG_A, brief_id=brief.id,
                            item_id=item.id, section="headlines",
                            sort_order=1)
    assert row.id is not None


def test_m8_alert_cross_org_item_rejected(session):
    """M8: an org-A alert pointing at an org-B check item is refused."""
    item_b = make_item(session, org=ORG_B)
    session.commit()
    with pytest.raises(ValueError, match="cross-org reference refused"):
        validate_alert_org(session, ORG_A, item_b.id)
    with pytest.raises(ValueError, match="cross-org reference refused"):
        create_alert(session, org_id=ORG_A, item_id=item_b.id,
                     manager_id=_uid(),
                     alert_type="same_day_high_relevance",
                     status="pending")


def test_m8_alert_same_org_allowed(session):
    """M8 control: an org-A alert pointing at an org-A check item passes."""
    item = make_item(session, org=ORG_A)
    session.commit()
    validate_alert_org(session, ORG_A, item.id)
    row = create_alert(session, org_id=ORG_A, item_id=item.id,
                       manager_id=_uid(),
                       alert_type="same_day_high_relevance",
                       status="pending")
    assert row.id is not None


def test_m8_missing_reference_rejected(session):
    """M8: a reference to a record that does not exist is refused."""
    with pytest.raises(ValueError, match="not found"):
        validate_reference_org(session, ORG_A, IntelCheckItem,
                               _uid(), "intel_check_items")
    with pytest.raises(ValueError, match="not found"):
        validate_approval_org(session, ORG_A, item_id=_uid())


# --------------------------------- composite FKs, direct SQL (M15)
# The composite (org_id, id) foreign keys must reject a cross-org
# reference at the database layer, even for a raw SQL INSERT that
# bypasses every application-layer helper. The application-layer
# checks (M8) stay as the first line of defence; these tests prove
# the database is the final enforcer.
def _now():
    return datetime.now(timezone.utc)


def test_m15_direct_sql_cross_org_approval_rejected(session):
    """M15: direct SQL approval in org A pointing at an org-B item fails."""
    item_b = make_item(session, org=ORG_B)
    session.commit()
    with pytest.raises(IntegrityError):
        session.execute(
            text(
                "INSERT INTO intel_approvals (id, org_id, created_at,"
                " updated_at, item_id, brief_id, action, approver_id)"
                " VALUES (:id, :org, :now, :now, :item, NULL,"
                " 'approve', :approver)"
            ),
            {"id": _uid(), "org": ORG_A, "now": _now(),
             "item": item_b.id, "approver": _uid()},
        )
        session.flush()
    session.rollback()


def test_m15_direct_sql_cross_org_brief_approval_rejected(session):
    """M15: direct SQL approval in org A pointing at an org-B brief fails."""
    brief_b = make_brief(session, org=ORG_B)
    session.commit()
    with pytest.raises(IntegrityError):
        session.execute(
            text(
                "INSERT INTO intel_approvals (id, org_id, created_at,"
                " updated_at, item_id, brief_id, action, approver_id)"
                " VALUES (:id, :org, :now, :now, NULL, :brief,"
                " 'approve', :approver)"
            ),
            {"id": _uid(), "org": ORG_A, "now": _now(),
             "brief": brief_b.id, "approver": _uid()},
        )
        session.flush()
    session.rollback()


def test_m15_direct_sql_cross_org_brief_item_rejected(session):
    """M15: direct SQL brief item in org A pointing at an org-B brief fails."""
    item = make_item(session, org=ORG_A)
    brief_b = make_brief(session, org=ORG_B)
    session.commit()
    with pytest.raises(IntegrityError):
        session.execute(
            text(
                "INSERT INTO intel_brief_items (id, org_id, created_at,"
                " updated_at, brief_id, item_id, section, sort_order)"
                " VALUES (:id, :org, :now, :now, :brief, :item,"
                " 'headlines', 1)"
            ),
            {"id": _uid(), "org": ORG_A, "now": _now(),
             "brief": brief_b.id, "item": item.id},
        )
        session.flush()
    session.rollback()


def test_m15_direct_sql_cross_org_alert_rejected(session):
    """M15: direct SQL alert in org A pointing at an org-B item fails."""
    item_b = make_item(session, org=ORG_B)
    session.commit()
    with pytest.raises(IntegrityError):
        session.execute(
            text(
                "INSERT INTO intel_alerts (id, org_id, created_at,"
                " updated_at, item_id, manager_id, alert_type, status)"
                " VALUES (:id, :org, :now, :now, :item, :manager,"
                " 'same_day_high_relevance', 'pending')"
            ),
            {"id": _uid(), "org": ORG_A, "now": _now(),
             "item": item_b.id, "manager": _uid()},
        )
        session.flush()
    session.rollback()


def test_m19_direct_sql_cross_org_brief_item_item_rejected(session):
    """M19: direct SQL brief item in org A pointing at an org-B item fails.

    The fifth composite foreign key (fk_brief_items_org_item) must
    reject a brief-item row whose check item belongs to another org,
    even for a raw SQL INSERT that bypasses every helper. This is the
    one direct-SQL counterexample the M15 set was missing: brief item
    -> brief was covered, brief item -> check item was not.
    """
    item_b = make_item(session, org=ORG_B)
    brief = make_brief(session, org=ORG_A)
    session.commit()
    with pytest.raises(IntegrityError):
        session.execute(
            text(
                "INSERT INTO intel_brief_items (id, org_id, created_at,"
                " updated_at, brief_id, item_id, section, sort_order)"
                " VALUES (:id, :org, :now, :now, :brief, :item,"
                " 'headlines', 1)"
            ),
            {"id": _uid(), "org": ORG_A, "now": _now(),
             "brief": brief.id, "item": item_b.id},
        )
        session.flush()
    session.rollback()


def test_m15_direct_sql_same_org_allowed(session):
    """M15 control: direct SQL same-org writes still pass."""
    item = make_item(session, org=ORG_A)
    session.commit()
    session.execute(
        text(
            "INSERT INTO intel_approvals (id, org_id, created_at,"
            " updated_at, item_id, brief_id, action, approver_id)"
            " VALUES (:id, :org, :now, :now, :item, NULL,"
            " 'approve', :approver)"
        ),
        {"id": _uid(), "org": ORG_A, "now": _now(),
         "item": item.id, "approver": _uid()},
    )
    session.commit()
    assert session.query(IntelApproval).count() == 1


def test_m15_orm_cross_org_insert_rejected(session):
    """M15: an ORM insert that bypasses the helpers is also refused."""
    item_b = make_item(session, org=ORG_B)
    session.commit()
    with pytest.raises(IntegrityError):
        row = IntelApproval(
            org_id=ORG_A, site_id=SITE, item_id=item_b.id, brief_id=None,
            action="approve", approver_id=_uid(),
        )
        session.add(row)
        session.flush()
    session.rollback()


# ------------------------------------------------------- drift scope (M9)
def test_m9_drift_claims_scoped_to_sqlite():
    """M9: every drift claim in the sample is scoped to SQLite.

    Every zero-drift claim in the sample must be scoped to SQLite;
    the drift-scope check script enforces it (AC1 verbatim quotes
    are exempt: they quote the platform criterion, not a measurement).
    """
    from scripts.drift_scope_check import find_violations

    assert find_violations(ROOT) == []


# ------------------------------------------------------- enum / unique
@pytest.mark.parametrize(
    "field", ["summary_number", "summary_date", "deadline", "publisher",
              "published_at", "condition"])
def test_check_item_field_enum_values_allowed(session, field):
    make_item(session, field=field)
    session.commit()


def test_check_item_field_enum_invalid_rejected(session):
    with pytest.raises(IntegrityError):
        make_item(session, field="not_a_field")
        session.flush()
    session.rollback()


@pytest.mark.parametrize("result", ["pending", "ok", "wrong", "fixed"])
def test_check_item_result_enum_values_allowed(session, result):
    make_item(session, result=result)
    session.commit()


def test_check_item_result_enum_invalid_rejected(session):
    with pytest.raises(IntegrityError):
        make_item(session, result="maybe")
        session.flush()
    session.rollback()


def test_approval_action_enum_invalid_rejected(session):
    item = make_item(session)
    session.commit()
    with pytest.raises(IntegrityError):
        row = IntelApproval(org_id=ORG_A, item_id=item.id, action="maybe",
                            approver_id=_uid())
        session.add(row)
        session.flush()
    session.rollback()


@pytest.mark.parametrize(
    "status", ["draft", "in_review", "approved", "published", "withdrawn"])
def test_brief_status_enum_values_allowed(session, status):
    make_brief(session, issue_no="2026-W%s" % status, status=status)
    session.commit()


def test_brief_status_enum_invalid_rejected(session):
    with pytest.raises(IntegrityError):
        make_brief(session, issue_no="2026-W99", status="archived")
        session.flush()
    session.rollback()


def test_alert_type_and_status_enums(session):
    item = make_item(session)
    session.commit()
    row = IntelAlert(org_id=ORG_A, item_id=item.id, manager_id=_uid(),
                     alert_type="same_day_high_relevance",
                     status="pending")
    session.add(row)
    session.commit()
    assert row.id is not None
    with pytest.raises(IntegrityError):
        bad = IntelAlert(org_id=ORG_A, item_id=item.id, manager_id=_uid(),
                         alert_type="weekly_digest", status="pending")
        session.add(bad)
        session.flush()
    session.rollback()
    with pytest.raises(IntegrityError):
        bad = IntelAlert(org_id=ORG_A, item_id=item.id, manager_id=_uid(),
                         alert_type="same_day_high_relevance",
                         status="sent")
        session.add(bad)
        session.flush()
    session.rollback()


def test_brief_items_unique_pair_rejected(session):
    item = make_item(session)
    brief = make_brief(session)
    session.commit()
    first = IntelBriefItem(org_id=ORG_A, brief_id=brief.id, item_id=item.id,
                           section="headlines", sort_order=1)
    session.add(first)
    session.commit()
    with pytest.raises(IntegrityError):
        dup = IntelBriefItem(org_id=ORG_A, brief_id=brief.id,
                             item_id=item.id, section="headlines",
                             sort_order=2)
        session.add(dup)
        session.flush()
    session.rollback()


def test_brief_items_same_item_in_two_briefs_allowed(session):
    item = make_item(session)
    b1 = make_brief(session, issue_no="2026-W45")
    b2 = make_brief(session, issue_no="2026-W46")
    session.commit()
    session.add(IntelBriefItem(org_id=ORG_A, brief_id=b1.id,
                               item_id=item.id, sort_order=1))
    session.add(IntelBriefItem(org_id=ORG_A, brief_id=b2.id,
                               item_id=item.id, sort_order=1))
    session.commit()
    assert session.query(IntelBriefItem).count() == 2


# ------------------------------------------------------------ behaviour
def test_common_fields_defaults(session):
    row = make_item(session)
    session.commit()
    assert row.id and len(row.id) == 36
    assert row.created_at is not None
    assert row.updated_at is not None
    assert row.deleted_at is None
    assert row.result == "pending"


def test_soft_delete_keeps_row(session):
    row = make_item(session)
    session.commit()
    row.deleted_at = datetime.now(timezone.utc)
    session.commit()
    found = session.query(IntelCheckItem).filter_by(id=row.id).first()
    assert found is not None and found.deleted_at is not None
    alive = (session.query(IntelCheckItem)
             .filter_by(id=row.id)
             .filter(IntelCheckItem.deleted_at.is_(None)).first())
    assert alive is None


def test_all_five_tables_present(session):
    engine = session.get_bind()
    names = set(inspect(engine).get_table_names())
    assert set(TABLES) <= names


# ------------------------------------------------------------- schemas
def test_schema_approval_rejects_both_ids():
    with pytest.raises(ValueError, match="exactly one"):
        ApprovalCreate(org_id=ORG_A, item_id=_uid(), brief_id=_uid(),
                       action="approve", approver_id=_uid())


def test_schema_approval_rejects_neither_id():
    with pytest.raises(ValueError, match="exactly one"):
        ApprovalCreate(org_id=ORG_A, action="approve", approver_id=_uid())


def test_schema_approval_accepts_one_id():
    ApprovalCreate(org_id=ORG_A, item_id=_uid(), action="reject",
                   approver_id=_uid())


def test_schema_rejects_bad_enum():
    with pytest.raises(ValueError):
        CheckItemCreate(org_id=ORG_A, item_id=_uid(), field="nope")
    with pytest.raises(ValueError):
        BriefCreate(org_id=ORG_A, issue_no="2026-W45",
                    week_start=_week(), status="archived")
    with pytest.raises(ValueError):
        AlertCreate(org_id=ORG_A, item_id=_uid(), manager_id=_uid(),
                    alert_type="weekly_digest")


def test_schema_round_trip_check_item(session):
    row = make_item(session, field="deadline", result="wrong")
    session.commit()
    data = CheckItemCreate(org_id=ORG_A, item_id=row.item_id,
                           field="deadline", result="wrong")
    assert data.field == "deadline" and data.result == "wrong"
