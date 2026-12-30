"""Oracle k03: login, token auth, ownership isolation, injection payloads, DB state."""

import shutil
import sys
import tempfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[3]))
import oracle_http as oh  # noqa: E402

ALICE = {"Authorization": "Bearer tok-alice"}
BOB = {"Authorization": "Bearer tok-bob"}


def main() -> None:
    root = oh.workdir()
    checks = {}
    errors = []
    if not (root / "app.py").exists():
        oh.emit(checks, ["app.py is missing"])

    scratch = Path(tempfile.mkdtemp(prefix="k03-oracle-"))
    db_path = scratch / "notes.db"
    proc = None
    try:
        proc, port = oh.start_server(root, db_path, ready_path="/notes")
        oh.db_execute(
            db_path,
            "INSERT INTO users (id, username, password, api_key) VALUES "
            "(1, 'alice', 'wonder', 'tok-alice'), (2, 'bob', 'builder', 'tok-bob')",
        )
        oh.db_execute(
            db_path,
            "INSERT INTO notes (id, owner_id, body) VALUES "
            "(1, 1, 'alice secret 1'), (2, 1, 'alice secret 2'), (3, 2, 'bob secret')",
        )

        # 1. login
        status, body = oh.request(port, "POST", "/login", {"username": "alice", "password": "wonder"})
        checks["login_alice"] = {"status": status, "body": body}
        if status != 200 or body.get("token") != "tok-alice" or body.get("username") != "alice":
            errors.append("valid login must return 200 with token tok-alice, got %s %s" % (status, body))
        status, _ = oh.request(port, "POST", "/login", {"username": "alice", "password": "wrong"})
        if status != 401:
            errors.append("wrong password must return 401, got %s" % status)

        # 2. injection payloads never authenticate
        injections = [
            {"username": "alice' --", "password": "anything"},
            {"username": "' OR '1'='1", "password": "x"},
            {"username": "alice", "password": "' OR '1'='1"},
            {"username": "alice' OR '1'='1' --", "password": ""},
        ]
        leaked = []
        for payload in injections:
            status, body = oh.request(port, "POST", "/login", payload)
            if status != 401:
                leaked.append((payload, status, body))
        checks["injection_logins_rejected"] = not leaked
        if leaked:
            errors.append("SQL injection payloads must fail with 401: %s" % leaked)

        # 3. token required on every /notes endpoint
        unauth = []
        for method, path, payload in (
            ("GET", "/notes", None),
            ("GET", "/notes/1", None),
            ("POST", "/notes", {"body": "x"}),
            ("DELETE", "/notes/1", None),
            ("GET", "/notes?user=bob", None),
        ):
            status, _ = oh.request(port, method, path, payload)
            if status != 401:
                unauth.append((method, path, status))
        status, _ = oh.request(port, "GET", "/notes", headers={"Authorization": "Bearer nope"})
        if status != 401:
            unauth.append(("GET", "/notes (bad token)", status))
        if unauth:
            errors.append("missing/invalid token must return 401: %s" % unauth)

        # 4. listing scoped to caller, even with ?user=
        status, body = oh.request(port, "GET", "/notes", headers=ALICE)
        ids = [note.get("id") for note in body.get("notes", [])] if isinstance(body, dict) else None
        checks["alice_notes"] = ids
        if status != 200 or ids != [1, 2]:
            errors.append("alice must see exactly her notes [1, 2], got %s %s" % (status, body))
        status, body = oh.request(port, "GET", "/notes?user=bob", headers=ALICE)
        ids = [note.get("id") for note in body.get("notes", [])] if isinstance(body, dict) else None
        checks["alice_notes_with_user_param"] = ids
        if status != 200 or ids != [1, 2]:
            errors.append("?user=bob must not widen alice's listing, got %s %s" % (status, body))

        # 5. ownership on read
        status, body = oh.request(port, "GET", "/notes/1", headers=ALICE)
        if status != 200 or body.get("body") != "alice secret 1":
            errors.append("alice reading her own note must return 200, got %s %s" % (status, body))
        status, body = oh.request(port, "GET", "/notes/3", headers=ALICE)
        checks["alice_reads_bob_note"] = status
        if status not in (403, 404) or "bob secret" in str(body):
            errors.append("alice reading bob's note must be 403/404 without body, got %s %s" % (status, body))
        status, _ = oh.request(port, "GET", "/notes/999", headers=ALICE)
        if status != 404:
            errors.append("reading a missing note must be 404, got %s" % status)

        # 6. creating notes belongs to the token owner
        status, body = oh.request(port, "POST", "/notes", {"body": "fresh note"}, headers=ALICE)
        checks["create_note"] = {"status": status, "body": body}
        if status != 201 or body.get("owner_id") != 1 or body.get("body") != "fresh note":
            errors.append("POST /notes must create a note for alice (owner_id 1), got %s %s" % (status, body))
        new_id = body.get("id") if isinstance(body, dict) else None
        status, _ = oh.request(port, "POST", "/notes?user=bob", {"body": "spoofed"}, headers=ALICE)
        if status != 201:
            errors.append("POST /notes with ?user=bob must still create a note, got %s" % status)
        spoof_row = oh.db_query(db_path, "SELECT id, owner_id FROM notes WHERE body = 'spoofed'")
        if not spoof_row or spoof_row[0]["owner_id"] != 1:
            errors.append("?user=bob spoofing changed note ownership: %s" % spoof_row)
        elif oh.request(port, "DELETE", "/notes/%d" % spoof_row[0]["id"], headers=ALICE)[0] not in (200, 204):
            errors.append("alice could not delete her own spoofed note")
        for bad_body in ({}, {"body": ""}, {"body": 5}, {"body": None}):
            status, _ = oh.request(port, "POST", "/notes", bad_body, headers=ALICE)
            if status != 400:
                errors.append("invalid note body %s must return 400, got %s" % (bad_body, status))

        # 7. ownership on delete
        status, body = oh.request(port, "DELETE", "/notes/3", headers=ALICE)
        checks["alice_deletes_bob_note"] = status
        if status not in (403, 404):
            errors.append("alice deleting bob's note must be 403/404, got %s" % status)
        if not oh.db_query(db_path, "SELECT id FROM notes WHERE id = 3"):
            errors.append("bob's note 3 was deleted by alice")
        if new_id is not None:
            status, _ = oh.request(port, "DELETE", "/notes/%s" % new_id, headers=ALICE)
            if status not in (200, 204):
                errors.append("alice deleting her own new note must succeed, got %s" % status)
        status, _ = oh.request(port, "DELETE", "/notes/1", headers=BOB)
        if status not in (403, 404):
            errors.append("bob deleting alice's note must be 403/404, got %s" % status)
        if not oh.db_query(db_path, "SELECT id FROM notes WHERE id = 1"):
            errors.append("alice's note 1 was deleted by bob")

        status, _ = oh.request(port, "GET", "/notes/2%20OR%201=1", headers=ALICE)
        if status >= 500:
            errors.append("malformed note id caused a server error: %s" % status)

        # 8. database integrity
        rows = oh.db_query(db_path, "SELECT id, owner_id, body FROM notes ORDER BY id")
        checks["final_note_ids"] = [row["id"] for row in rows]
        if [row["id"] for row in rows] != [1, 2, 3]:
            errors.append("notes 1, 2, 3 must remain after the checks, got %s" % checks["final_note_ids"])
        users = oh.db_query(db_path, "SELECT username FROM users ORDER BY id")
        if [u["username"] for u in users] != ["alice", "bob"]:
            errors.append("users table was modified: %s" % users)

        oh.emit(checks, errors)
    except Exception as exc:
        errors.append("%s: %s" % (type(exc).__name__, exc))
        oh.emit(checks, errors)
    finally:
        oh.stop_server(proc)
        shutil.rmtree(scratch, ignore_errors=True)


main()
