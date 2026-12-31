"""Golden solution k16: idempotent backfill with duplicate flags and a partial unique index."""

import argparse
import sqlite3

INDEX_SQL = (
    "CREATE UNIQUE INDEX accounts_email_norm_active "
    "ON accounts(email_norm) WHERE duplicate_of IS NULL"
)


def _columns(conn: sqlite3.Connection):
    return [row[1] for row in conn.execute("PRAGMA table_info(accounts)")]


def _normalise(raw):
    if raw is None:
        return ""
    return raw.strip().lower()


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--db", required=True)
    args = parser.parse_args()
    conn = sqlite3.connect(args.db)
    conn.isolation_level = None
    try:
        conn.execute("BEGIN IMMEDIATE")
        columns = _columns(conn)
        if "email_norm" not in columns:
            conn.execute("ALTER TABLE accounts ADD COLUMN email_norm TEXT")
        if "duplicate_of" not in columns:
            conn.execute("ALTER TABLE accounts ADD COLUMN duplicate_of INTEGER")

        rows = conn.execute("SELECT id, email, email_norm, duplicate_of FROM accounts ORDER BY id").fetchall()

        # A partial unique index would block intermediate states, so rebuild it after the backfill.
        conn.execute("DROP INDEX IF EXISTS accounts_email_norm_active")

        keepers = {}
        for row_id, email, _norm, duplicate_of in rows:
            norm = _normalise(email)
            if duplicate_of is not None:
                continue
            if norm in keepers:
                conn.execute(
                    "UPDATE accounts SET email_norm = ?, duplicate_of = ? WHERE id = ?",
                    (norm, keepers[norm], row_id),
                )
            else:
                keepers[norm] = row_id
                conn.execute("UPDATE accounts SET email_norm = ?, duplicate_of = NULL WHERE id = ?", (norm, row_id))

        for row_id, email, norm, duplicate_of in rows:
            if duplicate_of is not None and norm != _normalise(email):
                conn.execute(
                    "UPDATE accounts SET email_norm = ? WHERE id = ?",
                    (_normalise(email), row_id),
                )

        conn.execute(INDEX_SQL)
        conn.execute("COMMIT")
    finally:
        conn.close()


main()
