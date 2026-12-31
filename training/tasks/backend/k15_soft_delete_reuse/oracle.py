"""Oracle k07: partial unique index, soft delete visibility, email reuse, restore conflicts, races."""

import shutil
import sys
import tempfile
import threading
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[3]))
import oracle_http as oh  # noqa: E402


def main() -> None:
    root = oh.workdir()
    checks = {}
    errors = []
    if not (root / "app.py").exists():
        oh.emit(checks, ["app.py is missing"])

    scratch = Path(tempfile.mkdtemp(prefix="k07-oracle-"))
    db_path = scratch / "accounts.db"
    proc = None
    try:
        proc, port = oh.start_server(root, db_path, ready_path="/accounts")

        # 1. schema: partial unique index on email, no table-level unique(email)
        index_rows = oh.db_query(db_path, "PRAGMA index_list(accounts)")
        checks["indexes"] = [dict(row) for row in index_rows]
        by_name = {row["name"]: row for row in index_rows}
        if "ix_accounts_email_active" not in by_name:
            errors.append("missing partial unique index ix_accounts_email_active on accounts(email) WHERE deleted_at IS NULL")
        else:
            info = by_name["ix_accounts_email_active"]
            columns = [row["name"] for row in oh.db_query(db_path, "PRAGMA index_info(ix_accounts_email_active)")]
            if columns != ["email"]:
                errors.append("ix_accounts_email_active must cover only email, got %s" % columns)
            if not info.get("unique"):
                errors.append("ix_accounts_email_active must be a UNIQUE index")
            if not info.get("partial"):
                errors.append("ix_accounts_email_active must be a partial index (WHERE deleted_at IS NULL)")
        for row in index_rows:
            if row.get("origin") == "u" and row.get("name", "").startswith("sqlite_autoindex"):
                errors.append("accounts must not keep a table-level UNIQUE(email) constraint")
            if row.get("unique") and row["name"] != "ix_accounts_email_active":
                errors.append("unexpected extra unique index on accounts: %s" % row["name"])

        # 2. validation
        for payload in ({}, {"email": "", "display_name": "x"}, {"email": "a@x", "display_name": 3}):
            status, _ = oh.request(port, "POST", "/accounts", payload)
            if status != 400:
                errors.append("invalid create payload %s must return 400, got %s" % (payload, status))

        # 3. basic create/list/get
        status, alice = oh.request(port, "POST", "/accounts", {"email": "alice@x", "display_name": "Alice"})
        if status != 201 or alice.get("email") != "alice@x" or not isinstance(alice.get("id"), int):
            errors.append("creating alice must return 201 with id/email/display_name, got %s %s" % (status, alice))
        alice_id = alice.get("id")
        status, body = oh.request(port, "POST", "/accounts", {"email": "alice@x", "display_name": "Alice2"})
        if status != 409:
            errors.append("duplicate active email must return 409, got %s %s" % (status, body))
        status, bob = oh.request(port, "POST", "/accounts", {"email": "bob@x", "display_name": "Bob"})
        bob_id = bob.get("id")
        status, listing = oh.request(port, "GET", "/accounts")
        ids = [item.get("id") for item in listing.get("accounts", [])]
        checks["initial_list"] = ids
        if status != 200 or ids != [alice_id, bob_id]:
            errors.append("GET /accounts must list active accounts in id order, got %s %s" % (status, listing))

        # 4. soft delete keeps the row and hides the account
        status, body = oh.request(port, "DELETE", "/accounts/%d" % alice_id)
        if status != 200 or body.get("id") != alice_id or body.get("ok") is not True:
            errors.append("DELETE must return 200 {ok: true, id}, got %s %s" % (status, body))
        status, _ = oh.request(port, "GET", "/accounts/%d" % alice_id)
        if status != 404:
            errors.append("a soft-deleted account must return 404 on GET, got %s" % status)
        status, listing = oh.request(port, "GET", "/accounts")
        ids = [item.get("id") for item in listing.get("accounts", [])]
        checks["list_after_delete"] = ids
        if ids != [bob_id]:
            errors.append("GET /accounts must hide soft-deleted rows, got %s" % ids)
        row = oh.db_query(db_path, "SELECT id, deleted_at FROM accounts WHERE id = ?", (alice_id,))
        checks["alice_row_after_delete"] = row
        if len(row) != 1 or not row[0].get("deleted_at"):
            errors.append("DELETE must keep the row and set deleted_at, got %s" % row)
        status, _ = oh.request(port, "DELETE", "/accounts/%d" % alice_id)
        if status != 404:
            errors.append("deleting an already-deleted account must return 404, got %s" % status)
        status, _ = oh.request(port, "DELETE", "/accounts/9999")
        if status != 404:
            errors.append("deleting a missing account must return 404, got %s" % status)

        # 5. restore a deleted account when the email is free
        status, body = oh.request(port, "POST", "/accounts/%d/restore" % alice_id)
        checks["restore_free"] = body
        if status != 200 or body.get("id") != alice_id or body.get("email") != "alice@x":
            errors.append("restoring a deleted account with a free email must return 200, got %s %s" % (status, body))
        status, body = oh.request(port, "GET", "/accounts/%d" % alice_id)
        if status != 200 or body.get("email") != "alice@x":
            errors.append("a restored account must be visible again, got %s %s" % (status, body))
        status, _ = oh.request(port, "POST", "/accounts/%d/restore" % alice_id)
        if status != 404:
            errors.append("restoring an active account must return 404, got %s" % status)
        status, _ = oh.request(port, "POST", "/accounts/9999/restore")
        if status != 404:
            errors.append("restoring a missing account must return 404, got %s" % status)

        # 6. reuse the deleted email; restoring the old row must now conflict
        oh.request(port, "DELETE", "/accounts/%d" % alice_id)
        status, carol = oh.request(port, "POST", "/accounts", {"email": "alice@x", "display_name": "Carol"})
        carol_id = carol.get("id")
        checks["reuse"] = {"status": status, "id": carol_id}
        if status != 201 or carol_id == alice_id:
            errors.append("a deleted account's email must be reusable by a new row, got %s %s" % (status, carol))
        status, body = oh.request(port, "POST", "/accounts/%d/restore" % alice_id)
        if status != 409:
            errors.append("restoring an old row while a new active row holds its email must return 409, got %s %s" % (status, body))
        status, listing = oh.request(port, "GET", "/accounts")
        ids = [item.get("id") for item in listing.get("accounts", [])]
        checks["list_after_reuse"] = ids
        if alice_id in ids or carol_id not in ids or bob_id not in ids:
            errors.append("only active rows may be listed after reuse, got %s" % ids)
        rows = oh.db_query(db_path, "SELECT COUNT(*) AS n FROM accounts WHERE email = 'alice@x'")
        if rows[0]["n"] != 2:
            errors.append("both the deleted and the new alice row must remain in the table, got %s" % rows)

        # 7. delete the new holder and restore the old row again -> succeeds
        oh.request(port, "DELETE", "/accounts/%d" % carol_id)
        status, body = oh.request(port, "POST", "/accounts/%d/restore" % alice_id)
        if status != 200 or body.get("id") != alice_id:
            errors.append("after the holder is deleted the old row must restore cleanly, got %s %s" % (status, body))
        rows = oh.db_query(db_path, "SELECT id, deleted_at FROM accounts WHERE email = 'alice@x' ORDER BY id")
        checks["alice_rows_final"] = rows
        if [row["id"] for row in rows] != [alice_id, carol_id] or rows[0]["deleted_at"] is not None or rows[1]["deleted_at"] is None:
            errors.append("restoring must clear deleted_at only on the restored row, got %s" % rows)

        # 8. concurrent create of the same email: exactly one winner
        statuses = []
        lock = threading.Lock()

        def creator(index):
            try:
                status, _ = oh.request(port, "POST", "/accounts", {"email": "race@x", "display_name": "R%d" % index})
                with lock:
                    statuses.append(status)
            except Exception as exc:  # noqa: BLE001
                with lock:
                    statuses.append("%s: %s" % (type(exc).__name__, exc))

        threads = [threading.Thread(target=creator, args=(i,)) for i in range(10)]
        for thread in threads:
            thread.start()
        for thread in threads:
            thread.join(timeout=60)
        checks["race_create"] = statuses
        if sorted(str(s) for s in statuses) != ["201"] + ["409"] * 9:
            errors.append("10 concurrent creates of one email must give 1x201 and 9x409, got %s" % statuses)
        rows = oh.db_query(db_path, "SELECT COUNT(*) AS n FROM accounts WHERE email = 'race@x' AND deleted_at IS NULL")
        if rows[0]["n"] != 1:
            errors.append("exactly one active row may exist for race@x, got %s" % rows)

        # 9. concurrent restore of two deleted rows sharing an email: exactly one winner
        status, d1 = oh.request(port, "POST", "/accounts", {"email": "dup@x", "display_name": "D1"})
        d1_id = d1.get("id")
        oh.request(port, "DELETE", "/accounts/%d" % d1_id)
        status, d2 = oh.request(port, "POST", "/accounts", {"email": "dup@x", "display_name": "D2"})
        d2_id = d2.get("id")
        oh.request(port, "DELETE", "/accounts/%d" % d2_id)
        restore_statuses = []

        def restorer(account_id):
            try:
                status, _ = oh.request(port, "POST", "/accounts/%d/restore" % account_id)
                with lock:
                    restore_statuses.append(status)
            except Exception as exc:  # noqa: BLE001
                with lock:
                    restore_statuses.append("%s: %s" % (type(exc).__name__, exc))

        threads = [threading.Thread(target=restorer, args=(account_id,)) for account_id in (d1_id, d2_id)]
        for thread in threads:
            thread.start()
        for thread in threads:
            thread.join(timeout=60)
        checks["race_restore"] = restore_statuses
        if len(restore_statuses) != 2 or sorted(str(s) for s in restore_statuses) != ["200", "409"]:
            errors.append("two concurrent restores of one email must give one 200 and one 409, got %s" % restore_statuses)
        rows = oh.db_query(db_path, "SELECT COUNT(*) AS n FROM accounts WHERE email = 'dup@x' AND deleted_at IS NULL")
        if rows[0]["n"] != 1:
            errors.append("exactly one active row may exist for dup@x after the restore race, got %s" % rows)

        oh.emit(checks, errors)
    except Exception as exc:
        errors.append("%s: %s" % (type(exc).__name__, exc))
        oh.emit(checks, errors)
    finally:
        oh.stop_server(proc)
        shutil.rmtree(scratch, ignore_errors=True)


main()
