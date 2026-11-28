#!/usr/bin/env bash
# #2169 sample: one-command self-test (setup.sh)
#
# Steps: 1/5 pytest; 2/5 mutation self-proof; 3/5 alembic check
# (zero drift on a scratch SQLite database); 4/5 drift-scope check
# (every zero-drift claim scoped to SQLite); 5/5 MANIFEST check.
# Any failing step exits non-zero. venv is created inside the repo
# (home directory), never under /tmp.
set -u
cd "$(dirname "$0")"

CANDIDATES=".venv/bin/python python3.12 python3.11 python3 python"

exists() { [ -x "$1" ] || command -v "$1" >/dev/null 2>&1; }

pick_py() {
  for c in $CANDIDATES; do
    if exists "$c"; then
      if "$c" -c "import sys; raise SystemExit(0 if sys.version_info >= (3, 11) else 1)" 2>/dev/null; then
        echo "$c"
        return 0
      fi
    fi
  done
  return 1
}

pick_test_py() {
  for c in $CANDIDATES; do
    if exists "$c"; then
      if "$c" -c "import pytest, sqlalchemy, alembic, pydantic" 2>/dev/null; then
        echo "$c"
        return 0
      fi
    fi
  done
  return 1
}

PY="$(pick_py)" || { echo "SELFTEST: FAIL (no Python >= 3.11)"; exit 1; }
TEST_PY="$(pick_test_py || true)"
if [ -z "$TEST_PY" ]; then
  echo "no interpreter with pytest/sqlalchemy/alembic/pydantic; creating .venv and installing..."
  mkdir -p .tmp-pip
  export TMPDIR="$PWD/.tmp-pip"
  "$PY" -m venv .venv || { echo "SELFTEST: FAIL (venv create failed)"; exit 1; }
  .venv/bin/pip install -q --no-cache-dir -r requirements.txt || { echo "SELFTEST: FAIL (pip install failed)"; exit 1; }
  TEST_PY="$(pick_test_py || true)"
fi
[ -n "$TEST_PY" ] || { echo "SELFTEST: FAIL (no test interpreter with deps)"; exit 1; }

echo "== 1/5 pytest =="
"$TEST_PY" -m pytest -q tests/ || { echo "SELFTEST: FAIL (pytest)"; exit 1; }

echo "== 2/5 mutation check =="
"$TEST_PY" scripts/mutation_check.py || { echo "SELFTEST: FAIL (mutation check)"; exit 1; }

echo "== 3/5 alembic check (zero drift, scratch SQLite) =="
DRILL_DB="$PWD/.drill-check.db"
rm -f "$DRILL_DB"
export INTEL_MODELS_DATABASE_URL="sqlite:///$DRILL_DB"
"$TEST_PY" -m alembic upgrade head || { echo "SELFTEST: FAIL (alembic upgrade)"; exit 1; }
"$TEST_PY" -m alembic downgrade base || { echo "SELFTEST: FAIL (alembic downgrade)"; exit 1; }
"$TEST_PY" -m alembic upgrade head || { echo "SELFTEST: FAIL (alembic re-upgrade)"; exit 1; }
"$TEST_PY" -m alembic check || { echo "SELFTEST: FAIL (alembic check drift)"; exit 1; }
rm -f "$DRILL_DB"

echo "== 4/5 drift-scope check (zero drift claims scoped to SQLite) =="
"$TEST_PY" scripts/drift_scope_check.py || { echo "SELFTEST: FAIL (drift-scope check)"; exit 1; }

echo "== 5/5 MANIFEST check =="
[ -f MANIFEST ] || { echo "SELFTEST: FAIL (MANIFEST missing)"; exit 1; }
(cd "$(pwd)" && sha256sum -c MANIFEST) || { echo "SELFTEST: FAIL (MANIFEST mismatch)"; exit 1; }

echo "SELFTEST: PASS"
