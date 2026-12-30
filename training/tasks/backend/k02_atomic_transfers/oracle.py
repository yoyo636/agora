"""Oracle k02: single transfers, error paths, then a concurrent storm with invariants."""

import shutil
import sys
import tempfile
import threading
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[3]))
import oracle_http as oh  # noqa: E402


def balances(db_path):
    rows = oh.db_query(db_path, "SELECT id, balance FROM accounts ORDER BY id")
    return {row["id"]: row["balance"] for row in rows}


def main() -> None:
    root = oh.workdir()
    checks = {}
    errors = []
    if not (root / "app.py").exists():
        oh.emit(checks, ["app.py is missing"])

    scratch = Path(tempfile.mkdtemp(prefix="k02-oracle-"))
    db_path = scratch / "bank.db"
    proc = None
    try:
        proc, port = oh.start_server(root, db_path, ready_path="/transfer")
        oh.db_execute(db_path, "INSERT INTO accounts (id, balance) VALUES (1, 900), (2, 100)")

        # 1. validation and missing accounts
        bad = []
        for payload, expected in (
            ({"from": 1, "to": 2, "amount": 0}, 400),
            ({"from": 1, "to": 2, "amount": -10}, 400),
            ({"from": 1, "to": 2, "amount": "5"}, 400),
            ({"from": 1, "to": 1, "amount": 5}, 400),
            ({"from": 1, "to": 2}, 400),
            ({"from": 1, "to": 99, "amount": 5}, 404),
            ({"from": 99, "to": 1, "amount": 5}, 404),
        ):
            status, _ = oh.request(port, "POST", "/transfer", payload)
            if status != expected:
                bad.append((payload, status, expected))
        checks["invalid_cases_ok"] = not bad
        if bad:
            errors.append("wrong status for invalid transfer: %s" % bad)
        if balances(db_path) != {1: 900, 2: 100}:
            errors.append("failed transfers must not change balances, got %s" % balances(db_path))

        # 2. one clean transfer
        status, body = oh.request(port, "POST", "/transfer", {"from": 1, "to": 2, "amount": 100})
        checks["single"] = {"status": status, "body": body}
        if status != 200 or body.get("from_balance") != 800 or body.get("to_balance") != 200:
            errors.append("single transfer 1->2 of 100 must return 200 with balances 800/200, got %s %s" % (status, body))
        if balances(db_path) != {1: 800, 2: 200}:
            errors.append("database after single transfer is %s" % balances(db_path))

        # 3. overdraft refused
        status, body = oh.request(port, "POST", "/transfer", {"from": 1, "to": 2, "amount": 100000})
        if status != 409:
            errors.append("overdraft must return 409, got %s %s" % (status, body))
        if balances(db_path) != {1: 800, 2: 200}:
            errors.append("overdraft changed balances: %s" % balances(db_path))

        # 4. concurrent storm: 16 clients x 6 attempts of 30 from account 1 (800 available)
        results = []
        lock = threading.Lock()
        barrier = threading.Barrier(16)

        def worker():
            barrier.wait()
            for _ in range(6):
                outcome = oh.request(port, "POST", "/transfer", {"from": 1, "to": 2, "amount": 30})
                with lock:
                    results.append(outcome)

        threads = [threading.Thread(target=worker) for _ in range(16)]
        for thread in threads:
            thread.start()
        for thread in threads:
            thread.join(timeout=60)
        statuses = [status for status, _ in results]
        ok_count = statuses.count(200)
        conflict_count = statuses.count(409)
        others = sorted(set(statuses) - {200, 409})
        checks["storm"] = {
            "requests": len(results),
            "ok": ok_count,
            "conflict": conflict_count,
            "other_statuses": others,
        }
        if len(results) != 96:
            errors.append("expected 96 concurrent transfer responses, got %d" % len(results))
        if others:
            errors.append("concurrent transfers returned unexpected statuses %s (no 500/503 allowed)" % others)
        if ok_count + conflict_count != len(results):
            errors.append("every transfer must end as 200 or 409")
        # 800 / 30 = 26 successful transfers, 20 left; all remaining attempts must be refused
        if ok_count != 26:
            errors.append("exactly 26 transfers of 30 can succeed from 800; got %d successes" % ok_count)
        final = balances(db_path)
        checks["final_balances"] = final
        if final != {1: 20, 2: 980}:
            errors.append("after the storm balances must be 20/980, got %s" % final)
        if sum(final.values()) != 1000:
            errors.append("money was created or destroyed: total is %d, must be 1000" % sum(final.values()))
        if any(value < 0 for value in final.values()):
            errors.append("negative balance present: %s" % final)

        # 5. a final transfer works in the other direction
        status, body = oh.request(port, "POST", "/transfer", {"from": 2, "to": 1, "amount": 20})
        if status != 200 or balances(db_path) != {1: 40, 2: 960}:
            errors.append("transfer 2->1 of 20 must leave 40/960, got %s %s db=%s" % (status, body, balances(db_path)))

        oh.emit(checks, errors)
    except Exception as exc:
        errors.append("%s: %s" % (type(exc).__name__, exc))
        oh.emit(checks, errors)
    finally:
        oh.stop_server(proc)
        shutil.rmtree(scratch, ignore_errors=True)


main()
