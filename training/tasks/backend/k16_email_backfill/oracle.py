"""Oracle k16: build a legacy database, run the migration twice, assert values + index."""

import json
import shutil
import sqlite3
import subprocess
import sys
import tempfile
from pathlib import Path

ORACLE_PREFIX = "ORACLE_RESULT "


def emit(checks, errors):
    print(ORACLE_PREFIX + json.dumps({"ok": not errors, "checks": checks, "errors": errors}))
    sys.exit(0 if not errors else 1)


LEGACY_ROWS = [
    (1, "Alice@Example.com ", "2026-01-01"),
    (2, "alice@example.com", "2026-01-02"),
    (3, "  ALICE@EXAMPLE.COM", "2026-01-03"),
    (4, "bob@example.com", "2026-01-04"),
    (5, " Carol@example.com", "2026-01-05"),
    (6, "carol@example.com  ", "2026-01-06"),
]


def snapshot(db_path):
    conn = sqlite3.connect(str(db_path))
    try:
        columns = [row[1] for row in conn.execute("PRAGMA table_info(accounts)")]
        rows = conn.execute("SELECT * FROM accounts ORDER BY id").fetchall()
        return columns, rows
    finally:
        conn.close()


def main() -> None:
    root = Path(sys.argv[1]).resolve()
    checks = {}
    errors = []
    if not (root / "migrate.py").exists():
        emit(checks, ["migrate.py is missing"])

    scratch = Path(tempfile.mkdtemp(prefix="k16-oracle-"))
    db_path = scratch / "app.db"
    try:
        conn = sqlite3.connect(str(db_path))
        conn.execute("CREATE TABLE accounts (id INTEGER PRIMARY KEY, email TEXT NOT NULL, created_at TEXT NOT NULL)")
        conn.executemany("INSERT INTO accounts (id, email, created_at) VALUES (?, ?, ?)", LEGACY_ROWS)
        conn.commit()
        conn.close()

        # first migration
        first = subprocess.run(
            [sys.executable, "migrate.py", "--db", str(db_path)],
            cwd=str(root),
            capture_output=True,
            text=True,
            timeout=60,
        )
        checks["first_rc"] = first.returncode
        if first.returncode != 0:
            errors.append("first migration exited %d: %s" % (first.returncode, (first.stderr or first.stdout).strip()[-300:]))
            emit(checks, errors)

        columns, rows = snapshot(db_path)
        checks["columns"] = columns
        if "email_norm" not in columns or "duplicate_of" not in columns:
            errors.append("accounts must gain email_norm and duplicate_of columns, got %s" % columns)
            emit(checks, errors)
        by_id = {row[0]: row for row in rows}
        checks["rows_after_first"] = [list(row) for row in rows]
        if len(rows) != len(LEGACY_ROWS):
            errors.append("rows must not be deleted: expected %d rows, got %d" % (len(LEGACY_ROWS), len(rows)))

        idx_norm = columns.index("email_norm")
        idx_dup = columns.index("duplicate_of")
        for row_id, email, created_at in LEGACY_ROWS:
            row = by_id.get(row_id)
            if row is None:
                errors.append("row id=%d disappeared" % row_id)
                continue
            if row[1] != email:
                errors.append("original email for id=%d must stay untouched, got %r" % (row_id, row[1]))
            want_norm = email.strip().lower()
            if row[idx_norm] != want_norm:
                errors.append("email_norm for id=%d must be %r, got %r" % (row_id, want_norm, row[idx_norm]))

        expected_dups = {1: None, 2: 1, 3: 1, 4: None, 5: None, 6: 5}
        for row_id, want in expected_dups.items():
            got = by_id[row_id][idx_dup]
            if got != want:
                errors.append("duplicate_of for id=%d must be %s, got %s" % (row_id, want, got))

        index_row = sqlite3.connect(str(db_path)).execute(
            "SELECT sql FROM sqlite_master WHERE type='index' AND name='accounts_email_norm_active'"
        ).fetchone()
        checks["index_sql"] = index_row[0] if index_row else None
        if index_row is None:
            errors.append("partial unique index accounts_email_norm_active is missing")
            emit(checks, errors)
        if not index_row[0] or "unique" not in index_row[0].lower() or "where" not in index_row[0].lower():
            errors.append("accounts_email_norm_active must be a partial UNIQUE index with a WHERE clause, got %r" % index_row[0])

        # index must reject a second active row with the same normalised email
        conn = sqlite3.connect(str(db_path))
        rejected = False
        try:
            conn.execute(
                "INSERT INTO accounts (id, email, created_at, email_norm, duplicate_of) VALUES (7, 'alice@example.com', '2026-01-07', 'alice@example.com', NULL)"
            )
            conn.commit()
        except sqlite3.IntegrityError:
            rejected = True
            conn.rollback()
        conn.close()
        checks["duplicate_active_rejected"] = rejected
        if not rejected:
            errors.append("the unique index must reject a second active row with the same email_norm")

        # second migration must be a clean no-op over the current rows
        before = snapshot(db_path)[1]
        second = subprocess.run(
            [sys.executable, "migrate.py", "--db", str(db_path)],
            cwd=str(root),
            capture_output=True,
            text=True,
            timeout=60,
        )
        checks["second_rc"] = second.returncode
        if second.returncode != 0:
            errors.append("second migration exited %d: %s" % (second.returncode, (second.stderr or second.stdout).strip()[-300:]))
        after = snapshot(db_path)[1]
        if after != before:
            errors.append("second migration must not change rows; before=%s after=%s" % (before, after))

        # a duplicate row that is flagged must be allowed to coexist with the keeper
        conn = sqlite3.connect(str(db_path))
        conn.execute(
            "INSERT INTO accounts (id, email, created_at) VALUES (8, 'Bob@Example.com', '2026-01-08')"
        )
        conn.commit()
        conn.close()
        third = subprocess.run(
            [sys.executable, "migrate.py", "--db", str(db_path)],
            cwd=str(root),
            capture_output=True,
            text=True,
            timeout=60,
        )
        checks["third_rc"] = third.returncode
        if third.returncode != 0:
            errors.append("third migration with new data exited %d: %s" % (third.returncode, (third.stderr or third.stdout).strip()[-300:]))
        else:
            conn = sqlite3.connect(str(db_path))
            conn.row_factory = sqlite3.Row
            row8 = conn.execute("SELECT email_norm, duplicate_of FROM accounts WHERE id = 8").fetchone()
            conn.close()
            checks["row8"] = None if row8 is None else [row8["email_norm"], row8["duplicate_of"]]
            if row8 is None or row8["email_norm"] != "bob@example.com" or row8["duplicate_of"] != 4:
                errors.append("a duplicate email inserted before re-running must be backfilled and flagged to keeper 4, got %s" % checks["row8"])

        emit(checks, errors)
    except Exception as exc:
        errors.append("%s: %s" % (type(exc).__name__, exc))
        emit(checks, errors)
    finally:
        shutil.rmtree(scratch, ignore_errors=True)


main()
