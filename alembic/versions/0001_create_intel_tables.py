"""Create the five intel tables (S5-INTEL-003, ClawHunt #2169).

Revision ID: 0001_create_intel_tables
Revises:
Create Date: 2026-11-28

Upgrade creates intel_check_items, intel_briefs, intel_approvals,
intel_brief_items and intel_alerts with the common fields
(id, org_id, site_id, created_at, created_by, updated_at, deleted_at),
the CHECK constraints for every enumerated value, UNIQUE
(org_id, issue_no) on intel_briefs, UNIQUE (brief_id, item_id) on
intel_brief_items, and the exactly-one-target CHECK on intel_approvals.
Cross-org references use composite (org_id, id) foreign keys (M15):
intel_check_items and intel_briefs carry UNIQUE (org_id, id) so the
composite keys have a unique parent, and a direct SQL write that
points across orgs fails at the database layer.
Downgrade drops the five tables in reverse dependency order, so
upgrade / downgrade is reversible and `alembic check` reports zero
drift on the SQLite drill database (acceptance criterion 1).
PostgreSQL 16 has not been run here; see README.
"""
from __future__ import annotations

import sqlalchemy as sa
from alembic import op

revision = "0001_create_intel_tables"
down_revision = None
branch_labels = None
depends_on = None

COMMON_COLUMNS = [
    sa.Column("id", sa.String(36), primary_key=True),
    sa.Column("org_id", sa.String(36), nullable=False),
    sa.Column("site_id", sa.String(36), nullable=True),
    sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
    sa.Column("created_by", sa.String(36), nullable=True),
    sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
    sa.Column("deleted_at", sa.DateTime(timezone=True), nullable=True),
]


def upgrade() -> None:
    op.create_table(
        "intel_check_items",
        *COMMON_COLUMNS,
        sa.Column("item_id", sa.String(36), nullable=False),
        sa.Column("field", sa.String(32), nullable=False),
        sa.Column("highlighted_text", sa.Text(), nullable=True),
        sa.Column("source_sentence_idx", sa.Integer(), nullable=True),
        sa.Column("source_sentence", sa.Text(), nullable=True),
        sa.Column("result", sa.String(16), nullable=False,
                  server_default=sa.text("'pending'")),
        sa.Column("checked_by", sa.String(36), nullable=True),
        sa.Column("checked_at", sa.DateTime(timezone=True), nullable=True),
        sa.UniqueConstraint("org_id", "id", name="uq_check_items_org_id"),
        sa.CheckConstraint(
            "field IN ('summary_number', 'summary_date', 'deadline',"
            " 'publisher', 'published_at', 'condition')",
            name="ck_check_items_field",
        ),
        sa.CheckConstraint(
            "result IN ('pending', 'ok', 'wrong', 'fixed')",
            name="ck_check_items_result",
        ),
    )
    op.create_index("ix_check_items_org_id", "intel_check_items", ["org_id"])
    op.create_index("ix_check_items_item_id", "intel_check_items", ["item_id"])

    op.create_table(
        "intel_briefs",
        *COMMON_COLUMNS,
        sa.Column("issue_no", sa.String(32), nullable=False),
        sa.Column("week_start", sa.DateTime(timezone=True), nullable=False),
        sa.Column("status", sa.String(16), nullable=False,
                  server_default=sa.text("'draft'")),
        sa.Column("compiled_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("approved_by", sa.String(36), nullable=True),
        sa.Column("approved_at", sa.DateTime(timezone=True), nullable=True),
        sa.UniqueConstraint("org_id", "id", name="uq_briefs_org_id"),
        sa.UniqueConstraint("org_id", "issue_no",
                            name="uq_briefs_org_issue_no"),
        sa.CheckConstraint(
            "status IN ('draft', 'in_review', 'approved', 'published',"
            " 'withdrawn')",
            name="ck_briefs_status",
        ),
    )
    op.create_index("ix_briefs_org_id", "intel_briefs", ["org_id"])

    op.create_table(
        "intel_approvals",
        *COMMON_COLUMNS,
        sa.Column("item_id", sa.String(36), nullable=True),
        sa.Column("brief_id", sa.String(36), nullable=True),
        sa.Column("action", sa.String(16), nullable=False),
        sa.Column("approver_id", sa.String(36), nullable=False),
        sa.Column("comment", sa.Text(), nullable=True),
        sa.ForeignKeyConstraint(
            ("org_id", "item_id"),
            ("intel_check_items.org_id", "intel_check_items.id"),
            name="fk_approvals_org_item",
        ),
        sa.ForeignKeyConstraint(
            ("org_id", "brief_id"),
            ("intel_briefs.org_id", "intel_briefs.id"),
            name="fk_approvals_org_brief",
        ),
        sa.CheckConstraint(
            "(item_id IS NULL AND brief_id IS NOT NULL) OR"
            " (item_id IS NOT NULL AND brief_id IS NULL)",
            name="ck_approvals_exactly_one_target",
        ),
        sa.CheckConstraint(
            "action IN ('approve', 'reject')",
            name="ck_approvals_action",
        ),
    )
    op.create_index("ix_approvals_org_id", "intel_approvals", ["org_id"])
    op.create_index("ix_approvals_item_id", "intel_approvals", ["item_id"])
    op.create_index("ix_approvals_brief_id", "intel_approvals", ["brief_id"])

    op.create_table(
        "intel_brief_items",
        *COMMON_COLUMNS,
        sa.Column("brief_id", sa.String(36), nullable=False),
        sa.Column("item_id", sa.String(36), nullable=False),
        sa.Column("section", sa.String(64), nullable=True),
        sa.Column("sort_order", sa.Integer(), nullable=False,
                  server_default=sa.text("0")),
        sa.ForeignKeyConstraint(
            ("org_id", "brief_id"),
            ("intel_briefs.org_id", "intel_briefs.id"),
            name="fk_brief_items_org_brief",
        ),
        sa.ForeignKeyConstraint(
            ("org_id", "item_id"),
            ("intel_check_items.org_id", "intel_check_items.id"),
            name="fk_brief_items_org_item",
        ),
        sa.UniqueConstraint("brief_id", "item_id",
                            name="uq_brief_items_brief_item"),
    )
    op.create_index("ix_brief_items_org_id", "intel_brief_items", ["org_id"])
    op.create_index("ix_brief_items_brief_id", "intel_brief_items",
                    ["brief_id"])

    op.create_table(
        "intel_alerts",
        *COMMON_COLUMNS,
        sa.Column("item_id", sa.String(36), nullable=False),
        sa.Column("manager_id", sa.String(36), nullable=False),
        sa.Column("alert_type", sa.String(64), nullable=False),
        sa.Column("status", sa.String(16), nullable=False,
                  server_default=sa.text("'pending'")),
        sa.Column("delivered_at", sa.DateTime(timezone=True), nullable=True),
        sa.ForeignKeyConstraint(
            ("org_id", "item_id"),
            ("intel_check_items.org_id", "intel_check_items.id"),
            name="fk_alerts_org_item",
        ),
        sa.CheckConstraint(
            "alert_type IN ('same_day_high_relevance')",
            name="ck_alerts_alert_type",
        ),
        sa.CheckConstraint(
            "status IN ('pending', 'delivered', 'read')",
            name="ck_alerts_status",
        ),
    )
    op.create_index("ix_alerts_org_id", "intel_alerts", ["org_id"])
    op.create_index("ix_alerts_item_id", "intel_alerts", ["item_id"])
    op.create_index("ix_alerts_manager_id", "intel_alerts", ["manager_id"])


def downgrade() -> None:
    op.drop_table("intel_alerts")
    op.drop_table("intel_brief_items")
    op.drop_table("intel_approvals")
    op.drop_table("intel_briefs")
    op.drop_table("intel_check_items")
