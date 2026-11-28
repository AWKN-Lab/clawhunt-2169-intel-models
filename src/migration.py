"""Migration helpers for S5-INTEL-003 (ClawHunt #2169).

Thin wrappers around the Alembic CLI/config API: upgrade to head,
downgrade to base, and the drift check (`alembic check` on the
SQLite drill database).
The migration itself lives in
alembic/versions/0001_create_intel_tables.py.
"""
from __future__ import annotations

import os
from pathlib import Path

from alembic import command
from alembic.config import Config

ROOT = Path(__file__).resolve().parents[1]


def _config(db_url: str) -> Config:
    cfg = Config(str(ROOT / "alembic.ini"))
    cfg.set_main_option("script_location", str(ROOT / "alembic"))
    os.environ["INTEL_MODELS_DATABASE_URL"] = db_url
    return cfg


def upgrade(db_url: str) -> None:
    """Run `alembic upgrade head` against db_url."""
    command.upgrade(_config(db_url), "head")


def downgrade(db_url: str) -> None:
    """Run `alembic downgrade base` against db_url."""
    command.downgrade(_config(db_url), "base")


def current_revision(db_url: str) -> str | None:
    """Return the current Alembic revision of db_url (None = no tables)."""
    from sqlalchemy import create_engine, text

    engine = create_engine(db_url)
    with engine.connect() as conn:
        if not conn.dialect.has_table(conn, "alembic_version"):
            return None
        row = conn.execute(
            text("SELECT version_num FROM alembic_version")
        ).fetchone()
        return row[0] if row else None


def check_zero_drift(db_url: str) -> list[str]:
    """Return the list of autogenerate differences
    (empty = zero drift on the SQLite drill database).

    Equivalent to `alembic check` for this single-revision history:
    compares the models metadata against the live database schema.
    PostgreSQL 16 has not been run here; see README.
    """
    from alembic.autogenerate import compare_metadata
    from alembic.migration import MigrationContext
    from sqlalchemy import create_engine

    from src.models import Base

    engine = create_engine(db_url)
    with engine.connect() as conn:
        ctx = MigrationContext.configure(conn, opts={"compare_type": True})
        diffs = compare_metadata(ctx, Base.metadata)
    return [str(d) for d in diffs]
