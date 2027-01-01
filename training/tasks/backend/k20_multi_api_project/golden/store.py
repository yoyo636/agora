"""Data layer for the notes service: migrations, accounts, tokens, cursor pagination."""

import hashlib
import json
import secrets
import sqlite3
import time

MIGRATIONS = [
    (1, "users_tokens", [
        "CREATE TABLE IF NOT EXISTS users ("
        "id INTEGER PRIMARY KEY AUTOINCREMENT, "
        "email TEXT NOT NULL UNIQUE, "
        "password_hash TEXT NOT NULL, "
        "created_at INTEGER NOT NULL)",
        "CREATE TABLE IF NOT EXISTS tokens ("
        "token TEXT PRIMARY KEY, "
        "user_id INTEGER NOT NULL, "
        "created_at INTEGER NOT NULL)",
    ]),
    (2, "notes_index", [
        "CREATE TABLE IF NOT EXISTS notes ("
        "id INTEGER PRIMARY KEY AUTOINCREMENT, "
        "user_id INTEGER NOT NULL, "
        "title TEXT NOT NULL, "
        "created_at INTEGER NOT NULL)",
        "CREATE INDEX IF NOT EXISTS ix_notes_user_cursor "
        "ON notes(user_id, created_at, id)",
    ]),
]


class Store:
    def __init__(self, db_path):
        self.db_path = db_path
        self.migrate()

    def connect(self):
        conn = sqlite3.connect(self.db_path, timeout=15.0)
        conn.row_factory = sqlite3.Row
        conn.execute("PRAGMA foreign_keys = ON")
        return conn

    def migrate(self):
        conn = self.connect()
        try:
            conn.execute(
                "CREATE TABLE IF NOT EXISTS schema_migrations ("
                "version INTEGER PRIMARY KEY, "
                "name TEXT NOT NULL, "
                "applied_at INTEGER NOT NULL)"
            )
            applied = {row["version"] for row in conn.execute("SELECT version FROM schema_migrations")}
            for version, name, statements in MIGRATIONS:
                if version in applied:
                    continue
                for statement in statements:
                    conn.execute(statement)
                conn.execute(
                    "INSERT INTO schema_migrations (version, name, applied_at) VALUES (?, ?, ?)",
                    (version, name, int(time.time() * 1000)),
                )
            conn.commit()
        finally:
            conn.close()

    def migration_versions(self):
        conn = self.connect()
        try:
            return sorted(row["version"] for row in conn.execute("SELECT version FROM schema_migrations"))
        finally:
            conn.close()

    @staticmethod
    def _hash(password):
        return hashlib.sha256(password.encode("utf-8")).hexdigest()

    def create_user(self, email, password):
        conn = self.connect()
        try:
            try:
                cur = conn.execute(
                    "INSERT INTO users (email, password_hash, created_at) VALUES (?, ?, ?)",
                    (email, self._hash(password), int(time.time() * 1000)),
                )
                conn.commit()
            except sqlite3.IntegrityError:
                return None
            return cur.lastrowid
        finally:
            conn.close()

    def login(self, email, password):
        conn = self.connect()
        try:
            row = conn.execute(
                "SELECT id, password_hash FROM users WHERE email = ?", (email,)
            ).fetchone()
            if row is None or row["password_hash"] != self._hash(password):
                return None
            token = secrets.token_hex(16)
            conn.execute(
                "INSERT INTO tokens (token, user_id, created_at) VALUES (?, ?, ?)",
                (token, row["id"], int(time.time() * 1000)),
            )
            conn.commit()
            return token
        finally:
            conn.close()

    def user_for_token(self, token):
        if not token:
            return None
        conn = self.connect()
        try:
            row = conn.execute("SELECT user_id FROM tokens WHERE token = ?", (token,)).fetchone()
            return row["user_id"] if row else None
        finally:
            conn.close()

    def create_note(self, user_id, title):
        created = int(time.time() * 1000)
        conn = self.connect()
        try:
            cur = conn.execute(
                "INSERT INTO notes (user_id, title, created_at) VALUES (?, ?, ?)",
                (user_id, title, created),
            )
            conn.commit()
            note_id = cur.lastrowid
        finally:
            conn.close()
        return {"id": note_id, "user_id": user_id, "title": title, "created_at": created}

    def notes_page(self, user_id, limit, cursor):
        """Keyset pagination over (created_at, id); cursor is opaque JSON."""
        conn = self.connect()
        try:
            after_created, after_id = 0, 0
            if cursor:
                try:
                    decoded = json.loads(cursor)
                    after_created = int(decoded["c"])
                    after_id = int(decoded["i"])
                except (ValueError, KeyError, TypeError):
                    return None
            rows = conn.execute(
                "SELECT id, title, created_at FROM notes "
                "WHERE user_id = ? AND (created_at > ? OR (created_at = ? AND id > ?)) "
                "ORDER BY created_at, id LIMIT ?",
                (user_id, after_created, after_created, after_id, limit),
            ).fetchall()
            notes = [dict(row) for row in rows]
            next_cursor = None
            if len(notes) == limit:
                last = notes[-1]
                next_cursor = json.dumps({"c": last["created_at"], "i": last["id"]}, separators=(",", ":"))
            return {"notes": notes, "next_cursor": next_cursor}
        finally:
            conn.close()
