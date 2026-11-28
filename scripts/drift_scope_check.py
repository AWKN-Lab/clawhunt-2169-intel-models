"""Drift-scope check for S5-INTEL-003 (ClawHunt #2169).

M9 guard: every drift claim in the sample must be scoped to the
SQLite drill database. The platform acceptance criterion itself is
quoted verbatim in the AC1 test docstrings; those lines are exempt
because they quote the criterion, not a measurement.

Rules, applied per line in the scanned files:
1. A line mentioning PostgreSQL must not also mention zero drift.
2. A line mentioning zero drift must mention SQLite on the same
   line, unless it is an exempt AC-verbatim line (contains "AC1:").
This script does not scan itself.

Exit 0 only if no violations. Run: python3 scripts/drift_scope_check.py
"""
from __future__ import annotations

import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SCAN_PATTERNS = (
    "src/*.py",
    "alembic/**/*.py",
    "README.md",
    "setup.sh",
    "tests/*.py",
    "scripts/*.py",
)
SELF_NAME = Path(__file__).name
DRIFT_RE = re.compile(r"zero[\s\-]drift|零漂移", re.IGNORECASE)
PG_RE = re.compile(r"postgresql", re.IGNORECASE)
SQLITE_RE = re.compile(r"sqlite", re.IGNORECASE)


def scan_files(root: Path) -> list[Path]:
    files: list[Path] = []
    for pattern in SCAN_PATTERNS:
        files.extend(sorted(root.glob(pattern)))
    return [f for f in files if f.is_file() and f.name != SELF_NAME]


def find_violations(root: Path) -> list[str]:
    """Return one entry per offending line (empty = all claims scoped)."""
    violations: list[str] = []
    for path in scan_files(root):
        rel = path.relative_to(root)
        for lineno, line in enumerate(
            path.read_text(encoding="utf-8").splitlines(), 1
        ):
            if "AC1:" in line:
                continue  # verbatim platform criterion quote
            has_drift = bool(DRIFT_RE.search(line))
            has_pg = bool(PG_RE.search(line))
            if has_pg and has_drift:
                violations.append(
                    "%s:%d: PostgreSQL line also claims zero drift: %s"
                    % (rel, lineno, line.strip())
                )
            elif has_drift and not SQLITE_RE.search(line):
                violations.append(
                    "%s:%d: zero-drift claim without SQLite scope: %s"
                    % (rel, lineno, line.strip())
                )
    return violations


def main() -> int:
    violations = find_violations(ROOT)
    for violation in violations:
        print(violation)
    print(
        "DRIFT SCOPE CHECK: %s (%d violation(s))"
        % ("PASS" if not violations else "FAIL", len(violations))
    )
    return 0 if not violations else 1


if __name__ == "__main__":
    raise SystemExit(main())
