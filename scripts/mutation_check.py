"""Mutation self-proof for S5-INTEL-003 (ClawHunt #2169).

Each mutation copies the sample tree to a temp dir, breaks one guard in
the copy, and runs the test that must catch it. A mutation is CAUGHT
when the target test fails on the buggy copy, MISSED when it still
passes. The mutation text must apply exactly once, otherwise the run
errors out instead of reporting a false PASS.
M1: approval exactly-one CHECK removed from models -> AC3 test
    (both ids inserted) must fail.
M2: UNIQUE (org_id, issue_no) removed from models -> AC2 duplicate
    issue_no test must fail.
M3: UNIQUE (brief_id, item_id) removed from models -> duplicate brief
    item test must fail.
M4: result enum CHECK removed from models -> invalid result test
    must fail.
M5: brief status CHECK removed from models -> invalid status test
    must fail.
M6: alert_type CHECK removed from models -> invalid alert type test
    must fail.
M7: migration creates intel_alerts under a wrong table name ->
    AC1 migration test (five tables present) must fail.
M8: Pydantic exactly-one validator disabled in schemas -> schema
    test (both ids) must fail.
M9: cross-org reference check disabled in constraints (M8 guard
    switched off) -> cross-org approval test must fail.
M10: composite (org_id, id) foreign key removed from models (M15
    guard switched off) -> direct-SQL cross-org alert test must
    fail (the database no longer rejects the write).
M11: composite (org_id, id) foreign key on brief items removed
    from models (M19 guard switched off) -> direct-SQL cross-org
    brief-item-to-item test must fail.

Run: python3 scripts/mutation_check.py
Exit 0 only if all 11 mutations are caught.
"""
from __future__ import annotations

import os
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
PY = sys.executable
SKIP_DIRS = {".venv", "__pycache__", ".pytest_cache", "evidence",
             ".tmp-pip", "dist"}
SKIP_FILES = {"intel_models.db"}


def copy_tree(dst: Path) -> None:
    for path in ROOT.rglob("*"):
        if not path.is_file():
            continue
        rel = path.relative_to(ROOT)
        if any(part in SKIP_DIRS for part in rel.parts):
            continue
        if rel.name in SKIP_FILES:
            continue
        target = dst / rel
        target.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(path, target)


def run_mutation(name: str, rel_path: str, old: str, new: str,
                 test_selector: str) -> bool:
    """Apply one mutation in a temp copy; return True if caught."""
    with tempfile.TemporaryDirectory(prefix="intel-mutation-") as tmp:
        tmp_path = Path(tmp) / "copy"
        copy_tree(tmp_path)
        target = tmp_path / rel_path
        text = target.read_text(encoding="utf-8")
        count = text.count(old)
        if count != 1:
            print("%s: ERROR mutation text found %d times (want 1)"
                  % (name, count))
            return False
        target.write_text(text.replace(old, new), encoding="utf-8")
        env = dict(os.environ, PYTHONPATH=str(tmp_path))
        proc = subprocess.run(
            [PY, "-m", "pytest", "-q", "-k", test_selector, "tests/"],
            cwd=tmp_path, env=env, capture_output=True, text=True,
            timeout=180,
        )
        caught = proc.returncode != 0 and test_selector in proc.stdout
        print("%s: %s" % (name, "CAUGHT" if caught else "MISSED"))
        if not caught:
            print(proc.stdout[-2000:])
            print(proc.stderr[-2000:])
        return caught


MUTATIONS = [
    ("M1", "src/models.py",
     '        CheckConstraint(\n'
     '            "(item_id IS NULL AND brief_id IS NOT NULL) OR"\n'
     '            " (item_id IS NOT NULL AND brief_id IS NULL)",\n'
     '            name="ck_approvals_exactly_one_target",\n'
     '        ),\n',
     "",
     "test_ac3_approval_with_both_ids_rejected"),
    ("M2", "src/models.py",
     '        UniqueConstraint("org_id", "issue_no",'
     ' name="uq_briefs_org_issue_no"),\n',
     "",
     "test_ac2_duplicate_issue_no_same_org_rejected"),
    ("M3", "src/models.py",
     '        UniqueConstraint("brief_id", "item_id",'
     ' name="uq_brief_items_brief_item"),\n',
     "",
     "test_brief_items_unique_pair_rejected"),
    ("M4", "src/models.py",
     '        CheckConstraint(\n'
     '            "result IN (\'pending\', \'ok\', \'wrong\', \'fixed\')",\n'
     '            name="ck_check_items_result",\n'
     '        ),\n',
     "",
     "test_check_item_result_enum_invalid_rejected"),
    ("M5", "src/models.py",
     '        CheckConstraint(\n'
     '            "status IN (\'draft\', \'in_review\', \'approved\','
     ' \'published\',"\n'
     '            " \'withdrawn\')",\n'
     '            name="ck_briefs_status",\n'
     '        ),\n',
     "",
     "test_brief_status_enum_invalid_rejected"),
    ("M6", "src/models.py",
     '        CheckConstraint(\n'
     '            "alert_type IN (\'same_day_high_relevance\')",\n'
     '            name="ck_alerts_alert_type",\n'
     '        ),\n',
     "",
     "test_alert_type_and_status_enums"),
    ("M7", "alembic/versions/0001_create_intel_tables.py",
     '    op.create_table(\n        "intel_alerts",',
     '    op.create_table(\n        "intel_alerts_typo",',
     "test_ac1_upgrade_downgrade_reversible_and_zero_drift"),
    ("M8", "src/schemas.py",
     "        if len(filled) != 1:",
     "        if False:",
     "test_schema_approval_rejects_both_ids"),
    ("M9", "src/constraints.py",
     "    if row.org_id != org_id:\n",
     "    if False:\n",
     "test_m8_approval_cross_org_item_rejected"),
    ("M10", "src/models.py",
     '        ForeignKeyConstraint(\n'
     '            ("org_id", "item_id"),\n'
     '            ("intel_check_items.org_id", "intel_check_items.id"),\n'
     '            name="fk_alerts_org_item",\n'
     '        ),\n',
     "",
     "test_m15_direct_sql_cross_org_alert_rejected"),
    ("M11", "src/models.py",
     '        ForeignKeyConstraint(\n'
     '            ("org_id", "item_id"),\n'
     '            ("intel_check_items.org_id", "intel_check_items.id"),\n'
     '            name="fk_brief_items_org_item",\n'
     '        ),\n',
     "",
     "test_m19_direct_sql_cross_org_brief_item_item_rejected"),
]


def main() -> int:
    results = [run_mutation(*m) for m in MUTATIONS]
    caught = sum(results)
    print("MUTATION CHECK: %s (%d/%d caught)"
          % ("PASS" if caught == len(results) else "FAIL",
             caught, len(results)))
    return 0 if caught == len(results) else 1


if __name__ == "__main__":
    raise SystemExit(main())
