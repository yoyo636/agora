"""Seed solution k16: normalises emails but forgets trimming, duplicates and the unique index."""

import argparse
import sqlite3


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--db", required=True)
    args = parser.parse_args()
    conn = sqlite3.connect(args.db)
    try:
        columns = [row[1] for row in conn.execute("PRAGMA table_info(accounts)")]
        if "email_norm" not in columns:
            conn.execute("ALTER TABLE accounts ADD COLUMN email_norm TEXT")
        conn.execute("UPDATE accounts SET email_norm = lower(email)")
        conn.commit()
    finally:
        conn.close()


main()
