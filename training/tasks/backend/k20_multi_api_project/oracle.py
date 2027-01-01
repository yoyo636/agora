"""Oracle k20: multi-file split, versioned migrations, Bearer auth, keyset pagination,
mid-walk insert stability, restart persistence."""

import ast
import sys
import tempfile
import urllib.parse
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[3]))
import oracle_http as oh  # noqa: E402


def bearer(token):
    return {"Authorization": "Bearer " + token}


def main() -> None:
    root = oh.workdir()
    checks = {}
    errors = []
    if not (root / "app.py").exists():
        oh.emit(checks, ["app.py is missing"])

    # 1. multi-file split: at least two .py files, app.py imports a local module
    py_files = sorted(p.name for p in root.glob("*.py"))
    checks["py_files"] = py_files
    if len(py_files) < 2:
        errors.append("the implementation must be split across at least two .py files")
    else:
        tree = ast.parse((root / "app.py").read_text())
        imported = set()
        for node in ast.walk(tree):
            if isinstance(node, ast.Import):
                imported.update(alias.name.split(".")[0] for alias in node.names)
            elif isinstance(node, ast.ImportFrom) and node.module and node.level == 0:
                imported.add(node.module.split(".")[0])
        local_imports = [name for name in imported if (root / (name + ".py")).exists()]
        checks["local_imports"] = local_imports
        if not local_imports:
            errors.append("app.py must import at least one module that lives next to it")

    scratch = Path(tempfile.mkdtemp(prefix="k20-oracle-"))
    db_path = scratch / "notes.db"
    proc = None
    try:
        proc, port = oh.start_server(root, db_path, ready_path="/")

        # 2. migrations: versions {1, 2}, no duplicates
        versions = sorted(row["version"] for row in oh.db_query(db_path, "SELECT version FROM schema_migrations"))
        checks["migration_versions"] = versions
        if versions != [1, 2]:
            errors.append("schema_migrations must contain exactly versions 1 and 2, got %s" % versions)
        count_rows = oh.db_query(db_path, "SELECT COUNT(*) AS n FROM schema_migrations")
        if count_rows and count_rows[0]["n"] != 2:
            errors.append("schema_migrations must hold exactly two rows")

        # 3. index on notes(user_id, created_at, id)
        names = [row["name"] for row in oh.db_query(db_path, "PRAGMA index_list(notes)")]
        if "ix_notes_user_cursor" not in names:
            errors.append("missing index ix_notes_user_cursor on notes")
        else:
            columns = [row["name"] for row in oh.db_query(db_path, "PRAGMA index_info(ix_notes_user_cursor)")]
            checks["index_columns"] = columns
            if columns != ["user_id", "created_at", "id"]:
                errors.append("ix_notes_user_cursor must cover (user_id, created_at, id), got %s" % columns)

        # 4. account validation
        for payload in ({"email": "no-at-sign", "password": "long-enough"},
                        {"email": "a@example.com", "password": "short"},
                        {"email": "", "password": "long-enough"},
                        {"password": "long-enough"}):
            status, _ = oh.request(port, "POST", "/users", payload)
            checks["user_400_%s" % (payload.get("email") or "missing")] = status
            if status != 400:
                errors.append("POST /users with %r must return 400, got %s" % (payload, status))
        status, _ = oh.request(port, "POST", "/users", {"email": "alice@example.com", "password": "hunter2secret"})
        if status != 201:
            errors.append("POST /users valid payload must return 201, got %s" % status)
        status, _ = oh.request(port, "POST", "/users", {"email": "alice@example.com", "password": "hunter2secret"})
        checks["user_duplicate_status"] = status
        if status != 409:
            errors.append("duplicate email must return 409, got %s" % status)

        # 5. plaintext password must not be stored
        user_rows = oh.db_query(db_path, "SELECT * FROM users")
        user_columns = sorted(user_rows[0].keys()) if user_rows else []
        checks["user_columns"] = user_columns
        if "password" in user_columns:
            errors.append("users table must not keep a plain `password` column")
        for row in user_rows:
            for value in row.values():
                if value == "hunter2secret":
                    errors.append("raw password found in the users table")

        # 6. sessions
        status, _ = oh.request(port, "POST", "/sessions", {"email": "alice@example.com", "password": "wrong-password"})
        checks["login_wrong_status"] = status
        if status != 401:
            errors.append("wrong password must return 401, got %s" % status)
        status, body = oh.request(port, "POST", "/sessions", {"email": "alice@example.com", "password": "hunter2secret"})
        checks["login_ok_status"] = status
        if status != 200 or not body.get("token"):
            errors.append("correct login must return 200 with a token, got %s %r" % (status, body))
            oh.emit(checks, errors)
        alice_token = body["token"]

        # 7. auth on notes
        status, _ = oh.request(port, "GET", "/notes")
        checks["notes_no_auth_status"] = status
        if status != 401:
            errors.append("GET /notes without credentials must return 401, got %s" % status)
        status, _ = oh.request(port, "GET", "/notes", headers=bearer("not-a-real-token"))
        checks["notes_bad_token_status"] = status
        if status != 401:
            errors.append("GET /notes with an invalid token must return 401, got %s" % status)
        status, _ = oh.request(port, "POST", "/notes", {"title": "x"})
        checks["note_create_no_auth_status"] = status
        if status != 401:
            errors.append("POST /notes without credentials must return 401, got %s" % status)
        status, _ = oh.request(port, "POST", "/notes", {"title": ""}, headers=bearer(alice_token))
        checks["note_empty_title_status"] = status
        if status != 400:
            errors.append("POST /notes with an empty title must return 400, got %s" % status)

        # 8. limit validation
        for bad in ("0", "101", "abc", "-3"):
            status, _ = oh.request(port, "GET", "/notes?limit=" + bad, headers=bearer(alice_token))
            checks["limit_%s_status" % bad] = status
            if status != 400:
                errors.append("GET /notes?limit=%s must return 400, got %s" % (bad, status))

        # 9. cursor walk with a mid-walk insert
        created = []
        for i in range(7):
            status, note = oh.request(port, "POST", "/notes", {"title": "note-%d" % i}, headers=bearer(alice_token))
            if status != 201:
                errors.append("POST /notes valid payload must return 201, got %s" % status)
            else:
                created.append(note["id"])

        collected, cursors_used, walks = [], 0, 0
        cursor = None
        while True:
            path = "/notes?limit=3" + (("&cursor=" + urllib.parse.quote(cursor, safe="")) if cursor else "")
            status, page = oh.request(port, "GET", path, headers=bearer(alice_token))
            if status != 200:
                errors.append("GET /notes?limit=3 walk step must return 200, got %s" % status)
                break
            walks += 1
            collected.extend(note["id"] for note in page.get("notes", []))
            next_cursor = page.get("next_cursor")
            if walks == 1:
                # insert two notes in the middle of the walk
                for i in range(2):
                    status, note = oh.request(port, "POST", "/notes", {"title": "late-%d" % i}, headers=bearer(alice_token))
                    if status == 201:
                        created.append(note["id"])
            if next_cursor is None:
                break
            if next_cursor == cursor:
                errors.append("pagination returned the same cursor twice")
                break
            cursor = next_cursor
            cursors_used += 1
            if walks > 50:
                errors.append("pagination walk did not terminate")
                break
        checks["walks"] = walks
        checks["cursor_steps"] = cursors_used
        expected = sorted(created)
        checks["collected_ids"] = collected
        if collected != expected:
            errors.append(
                "cursor walk must visit every note exactly once in (created_at, id) order; "
                "expected %r got %r" % (expected, collected)
            )
        if len(set(collected)) != len(collected):
            errors.append("cursor walk produced duplicate notes")

        # 10. ownership: a second user sees nothing of Alice's
        status, _ = oh.request(port, "POST", "/users", {"email": "bob@example.com", "password": "hunter2secret"})
        if status != 201:
            errors.append("second user signup must return 201, got %s" % status)
        status, bob = oh.request(port, "POST", "/sessions", {"email": "bob@example.com", "password": "hunter2secret"})
        if status != 200 or not bob.get("token"):
            errors.append("second user login must return 200 with a token")
            oh.emit(checks, errors)
        status, page = oh.request(port, "GET", "/notes", headers=bearer(bob["token"]))
        checks["bob_note_count"] = len(page.get("notes", []))
        if page.get("notes") != []:
            errors.append("GET /notes must return only the owner's notes; Bob must see none of Alice's")
        status, _ = oh.request(port, "POST", "/notes", {"title": "bobs-note"}, headers=bearer(bob["token"]))
        if status != 201:
            errors.append("Bob must be able to create his own note, got %s" % status)
    finally:
        oh.stop_server(proc)

    if errors:
        oh.emit(checks, errors)

    # 11. restart persistence: same db, token still valid, migrations not re-duplicated
    proc2 = None
    try:
        proc2, port = oh.start_server(root, db_path, ready_path="/")
        versions = sorted(row["version"] for row in oh.db_query(db_path, "SELECT version FROM schema_migrations"))
        checks["migration_versions_after_restart"] = versions
        if versions != [1, 2]:
            errors.append("restart must not duplicate migrations, got %s" % versions)
        status, page = oh.request(port, "GET", "/notes", headers=bearer(alice_token))
        checks["restart_token_status"] = status
        if status != 200:
            errors.append("the token must survive a server restart, got %s" % status)
        elif len(page.get("notes", [])) != 9:
            errors.append("Alice must still have 9 notes after restart, got %s" % len(page.get("notes", [])))
        note_rows = oh.db_query(db_path, "SELECT COUNT(*) AS n FROM notes")
        if note_rows and note_rows[0]["n"] != 10:
            errors.append("notes table must hold 10 rows after restart, got %s" % note_rows[0]["n"])
    finally:
        oh.stop_server(proc2)

    oh.emit(checks, errors)


main()
