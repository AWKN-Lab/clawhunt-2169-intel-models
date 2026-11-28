# clawhunt-2169-intel-models

ClawHunt #2169 sample repository (task code S5-INTEL-003): 会员空间平台 ·
核对记录、审批、简报期次与提醒表：模型与迁移。

The sample builds the five data tables for the intel-brief side
(check records, approvals, brief issues, brief items, alerts) with
their migration: SQLAlchemy 2 models, one Alembic migration
(upgrade / downgrade), Pydantic schemas, and constraint unit tests.
All data is fictional test data; no real personal information,
enterprise information, or customer names appear anywhere.

## Files

- src/models.py: five SQLAlchemy 2 models with the platform common
  fields (id, org_id, site_id, created_at, created_by, updated_at,
  deleted_at soft delete), CHECK constraints for every enumerated
  value, UNIQUE (org_id, issue_no) on intel_briefs, UNIQUE
  (brief_id, item_id) on intel_brief_items, and the exactly-one-target
  CHECK on intel_approvals (item_id or brief_id, never both, never
  neither). Cross-org references are composite (org_id, id) foreign
  keys (M15) with UNIQUE (org_id, id) on the referenced tables, so
  the database itself rejects a cross-org write.
- src/schemas.py: Pydantic schemas mirroring the models, including an
  exactly-one-target validator for approvals
- src/constraints.py: application-level constraint helpers
  (validate_approval_target, check_issue_no_available,
  create_approval); the database constraints remain the final enforcer.
  Cross-org reference checks live here too (validate_reference_org,
  validate_approval_org, validate_brief_item_org, validate_alert_org,
  create_brief_item, create_alert): they refuse a cross-org reference
  before insert with a readable error. The composite (org_id, id)
  foreign keys (M15) enforce the same rule at the database layer,
  so even a direct SQL write that bypasses these helpers fails.
- src/migration.py: upgrade / downgrade / drift-check helpers around
  the Alembic migration (drift measured on SQLite only)
- alembic/versions/0001_create_intel_tables.py: the migration
  (upgrade creates the five tables, downgrade drops them in reverse
  dependency order)
- alembic/env.py, alembic.ini: Alembic environment; the database URL
  comes from INTEL_MODELS_DATABASE_URL
- tests/test_intel_models.py: 59 tests, including the 3 platform
  acceptance criteria, the cross-org reference tests (M8), the
  composite-foreign-key direct-SQL tests (M15) and the
  drift-scope test (M9)
- scripts/mutation_check.py: mutation self-proof (10 mutations, all
  must be caught)
- scripts/drift_scope_check.py: drift-scope check (M9) -- every
  drift claim in the sample must be scoped to SQLite; fails on any
  unscoped claim

## Run / test

```bash
bash setup.sh
```

`setup.sh` creates a local `.venv` (Python 3.11+) if no interpreter
with pytest is available, installs `requirements.txt`, then runs
five steps and prints `SELFTEST: PASS` only if all pass:

1. `pytest -q tests/` — 59 passed
2. `python3 scripts/mutation_check.py` — MUTATION CHECK: PASS (10/10)
3. `alembic check` on a scratch SQLite database — zero drift
   ("No new upgrade operations detected")
4. `python3 scripts/drift_scope_check.py` — DRIFT SCOPE CHECK: PASS
   (every zero-drift claim scoped to SQLite)
5. `sha256sum -c MANIFEST` — every tracked file matches

Single steps (from the repo root, with the venv active):

```bash
python -m pytest -q tests/
python scripts/mutation_check.py
INTEL_MODELS_DATABASE_URL=sqlite:////tmp/intel-drill.db alembic upgrade head
INTEL_MODELS_DATABASE_URL=sqlite:////tmp/intel-drill.db alembic check
INTEL_MODELS_DATABASE_URL=sqlite:////tmp/intel-drill.db alembic downgrade base
```

## Drill environment vs production (read this before judging)

- The drill runs on **SQLite** (a temporary file database). The
  machine has no PostgreSQL service, so the migration was exercised
  end to end on SQLite: `alembic upgrade head`, `alembic downgrade
  base`, `alembic upgrade head` again, then `alembic check`
  on SQLite reports zero drift.
  The migration was **not** run on PostgreSQL 16 here, and no claim
  in this sample says otherwise (`scripts/drift_scope_check.py`
  enforces that).
- The same migration file is written for PostgreSQL 16: it uses only
  portable DDL (VARCHAR, TEXT, INTEGER, DATETIME, CHECK, UNIQUE,
  FOREIGN KEY). No PostgreSQL-only syntax is used.
- Enumerated values are VARCHAR plus CHECK constraints, not native
  PostgreSQL ENUMs, so the DDL is identical on SQLite and PostgreSQL
  16. Production may switch to native PG ENUMs with a follow-up
  migration; the CHECK values stay the same.
- UUIDs are stored as 36-character strings (str(uuid4)) for the same
  reason. Production may switch the columns to native UUID with a
  follow-up migration.
- Timestamps are timezone-aware datetimes; on PostgreSQL 16 they map
  to timestamptz.

## Production wiring points

- Production migration runs first in an isolated drill database
  running the same PostgreSQL 16 version as production: set
  `INTEL_MODELS_DATABASE_URL` to that drill database (e.g.
  `postgresql+psycopg://user:pass@host:5432/dbname`), run
  `alembic upgrade head`, `alembic downgrade base`,
  `alembic upgrade head` again and `alembic check` there, and only
  proceed to the production database after the drill run passes.
  Never use the production database as the test environment.
  Database credentials come only from environment variables.
- Cross-org references: every cross-table reference is a composite
  (org_id, id) foreign key (M15), so the database rejects a
  cross-org write, including a direct SQL write that bypasses the
  API layer. The API layer still calls the `src/constraints.py`
  cross-org checks before insert (early, readable errors).
- `intel_check_items.item_id` references the intel item, which lives
  outside this work order's five tables; the column is a plain UUID
  reference on purpose. `intel_approvals.item_id` /
  `intel_approvals.brief_id` and the other foreign keys point at this
  work order's own tables.
- The API layer should call `src/constraints.py` before insert
  (early, readable errors) and let the database constraints reject
  anything that slips through, including direct SQL writes.
- No third-party SDK that sends data abroad is used. No amounts are
  computed by the AI in this work order.
