"""Oracle k04: schema index, limit/cursor validation, full walk, inserts mid-walk."""

import shutil
import sys
import tempfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[3]))
import oracle_http as oh  # noqa: E402


def main() -> None:
    root = oh.workdir()
    checks = {}
    errors = []
    if not (root / "app.py").exists():
        oh.emit(checks, ["app.py is missing"])

    scratch = Path(tempfile.mkdtemp(prefix="k04-oracle-"))
    db_path = scratch / "items.db"
    proc = None
    try:
        proc, port = oh.start_server(root, db_path, ready_path="/items")
        oh.db_execute(db_path, "INSERT INTO users (id, name) VALUES (1, 'alice'), (2, 'bob')")
        for index in range(1, 26):
            oh.db_execute(
                db_path,
                "INSERT INTO items (id, owner_id, title, created_at) VALUES (?, ?, ?, ?)",
                (index, 1 if index % 2 else 2, "item-%d" % index, 5000 + (index // 2) * 10),
            )

        # 1. schema: composite index exists with the right columns
        index_rows = oh.db_query(db_path, "PRAGMA index_list(items)")
        names = [row["name"] for row in index_rows]
        checks["item_indexes"] = names
        if "ix_items_created_id" not in names:
            errors.append("missing composite index ix_items_created_id on items(created_at, id)")
        else:
            columns = [row["name"] for row in oh.db_query(db_path, "PRAGMA index_info(ix_items_created_id)")]
            checks["index_columns"] = columns
            if columns != ["created_at", "id"]:
                errors.append("ix_items_created_id must cover (created_at, id), got %s" % columns)

        # expected total order
        rows = oh.db_query(db_path, "SELECT id, owner_id, title, created_at FROM items")
        expected = [
            row["id"]
            for row in sorted(rows, key=lambda r: (r["created_at"], r["id"]), reverse=True)
        ]
        expected_by_id = {row["id"]: row for row in rows}

        # 2. validation
        bad = []
        for path in (
            "/items?limit=0",
            "/items?limit=51",
            "/items?limit=abc",
            "/items?cursor=not-a-real-cursor",
            "/items?cursor=",
            "/items?limit=10&cursor=%%%",
        ):
            status, _ = oh.request(port, "GET", path)
            if status != 400:
                bad.append((path, status))
        checks["validation_ok"] = not bad
        if bad:
            errors.append("invalid limit/cursor must return 400: %s" % bad)

        # 3. full walk with a limit that does not divide the data
        walk = []
        cursor = None
        page_sizes = []
        next_flags = []
        for _ in range(12):
            path = "/items?limit=7" + ("&cursor=%s" % cursor if cursor else "")
            status, body = oh.request(port, "GET", path)
            if status != 200:
                errors.append("page request %s returned %s %s" % (path, status, body))
                break
            page_items = body.get("items", [])
            if not isinstance(page_items, list):
                errors.append("items must be a list, got %s" % body)
                break
            page_sizes.append(len(page_items))
            walk.extend(item.get("id") for item in page_items)
            for item in page_items:
                source = expected_by_id.get(item.get("id"))
                if source is None:
                    errors.append("unknown item id in page: %s" % item)
                    continue
                owner = "alice" if source["owner_id"] == 1 else "bob"
                if item.get("owner") != owner or item.get("title") != source["title"] or item.get("created_at") != source["created_at"]:
                    errors.append("item %s is not the joined row: %s" % (item.get("id"), item))
            cursor = body.get("next_cursor")
            next_flags.append(cursor is not None)
            if cursor is None:
                break
            if not isinstance(cursor, str) or not cursor:
                errors.append("next_cursor must be a non-empty string, got %r" % (cursor,))
                break
        checks["walk_page_sizes"] = page_sizes
        checks["walk_count"] = len(walk)
        if page_sizes != [7, 7, 7, 4]:
            errors.append("limit=7 over 25 items must yield pages [7, 7, 7, 4], got %s" % page_sizes)
        if next_flags[:-1] and not all(next_flags[:-1]):
            errors.append("next_cursor must be present on every page except the last, flags=%s" % next_flags)
        if next_flags and next_flags[-1]:
            errors.append("next_cursor must be null on the final page")
        if walk != expected:
            errors.append("full walk order is wrong or has duplicates/gaps: got %s expected %s" % (walk, expected))

        # 4. inserts between pages must not shift the remaining pages
        status, first = oh.request(port, "GET", "/items?limit=10")
        first_ids = [item["id"] for item in first.get("items", [])]
        cursor = first.get("next_cursor")
        if first_ids != expected[:10] or not cursor:
            errors.append("first page before inserts wrong: ids=%s cursor=%r" % (first_ids, cursor))
        for new_id in (26, 27, 28):
            oh.db_execute(
                db_path,
                "INSERT INTO items (id, owner_id, title, created_at) VALUES (?, ?, ?, ?)",
                (new_id, 2 if new_id != 27 else 1, "new-%d" % new_id, 9999),
            )
        collected = list(first_ids)
        pages_after = 0
        while cursor and pages_after < 10:
            pages_after += 1
            status, body = oh.request(port, "GET", "/items?limit=10&cursor=%s" % cursor)
            if status != 200:
                errors.append("follow-up page returned %s %s" % (status, body))
                break
            collected.extend(item["id"] for item in body.get("items", []))
            cursor = body.get("next_cursor")
        checks["mid_walk_collected"] = collected
        if collected != expected:
            errors.append(
                "inserting new items mid-walk must leave the original snapshot intact: got %s expected %s" % (collected, expected)
            )
        status, fresh = oh.request(port, "GET", "/items?limit=10")
        fresh_ids = [item["id"] for item in fresh.get("items", [])]
        if fresh_ids[:3] != [28, 27, 26]:
            errors.append("new items with the latest created_at must lead the order, got %s" % fresh_ids[:5])

        oh.emit(checks, errors)
    except Exception as exc:
        errors.append("%s: %s" % (type(exc).__name__, exc))
        oh.emit(checks, errors)
    finally:
        oh.stop_server(proc)
        shutil.rmtree(scratch, ignore_errors=True)


main()
