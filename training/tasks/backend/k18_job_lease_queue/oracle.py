"""Oracle k05: schema index, validation, concurrent claim uniqueness, lease expiry, holder-checked ack/fail."""

import shutil
import sys
import tempfile
import threading
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[3]))
import oracle_http as oh  # noqa: E402


def main() -> None:
    root = oh.workdir()
    checks = {}
    errors = []
    if not (root / "app.py").exists():
        oh.emit(checks, ["app.py is missing"])

    scratch = Path(tempfile.mkdtemp(prefix="k05-oracle-"))
    db_path = scratch / "jobs.db"
    proc = None
    try:
        proc, port = oh.start_server(root, db_path, ready_path="/jobs/stats")

        # 1. schema: composite index on (state, lease_until)
        index_rows = oh.db_query(db_path, "PRAGMA index_list(jobs)")
        names = [row["name"] for row in index_rows]
        checks["job_indexes"] = names
        if "ix_jobs_state_lease" not in names:
            errors.append("missing index ix_jobs_state_lease on jobs(state, lease_until)")
        else:
            columns = [row["name"] for row in oh.db_query(db_path, "PRAGMA index_info(ix_jobs_state_lease)")]
            checks["index_columns"] = columns
            if columns != ["state", "lease_until"]:
                errors.append("ix_jobs_state_lease must cover (state, lease_until), got %s" % columns)

        # 2. validation
        status, _ = oh.request(port, "POST", "/jobs", {})
        checks["create_empty_status"] = status
        if status != 400:
            errors.append("POST /jobs without a name must return 400, got %s" % status)
        for payload in (
            {"name": "x", "worker": "", "lease_ms": 1000},
            {"name": "x", "worker": "w1", "lease_ms": 0},
            {"name": "x", "worker": "w1", "lease_ms": 600001},
            {"name": "x", "worker": "w1", "lease_ms": True},
        ):
            status, body = oh.request(port, "POST", "/jobs/claim", payload)
            if status != 400:
                errors.append("invalid claim payload %s must return 400, got %s %s" % (payload, status, body))
        status, _ = oh.request(port, "POST", "/jobs/9999/ack", {"worker": "w1"})
        if status != 404:
            errors.append("ack of a missing job must return 404, got %s" % status)

        # 3. concurrent claims: 30 jobs, 16 workers, each job handed out exactly once
        created = []
        for index in range(1, 31):
            status, body = oh.request(port, "POST", "/jobs", {"name": "job-%02d" % index})
            if status != 201 or not isinstance(body.get("id"), int) or body.get("state") != "pending":
                errors.append("creating job %d failed: %s %s" % (index, status, body))
            else:
                created.append(body["id"])
        if len(created) != 30:
            oh.emit(checks, errors or ["could not create 30 jobs"])

        claimed_ids = []
        lock = threading.Lock()
        failures = []

        def worker_loop(worker_name):
            try:
                for _ in range(60):
                    status, body = oh.request(
                        port, "POST", "/jobs/claim", {"worker": worker_name, "lease_ms": 60000}
                    )
                    if status != 200:
                        failures.append("%s claim -> %s %s" % (worker_name, status, body))
                        return
                    job = body.get("job")
                    if job is None:
                        return
                    with lock:
                        claimed_ids.append((job.get("id"), job.get("attempts")))
            except Exception as exc:  # noqa: BLE001
                failures.append("%s: %s: %s" % (worker_name, type(exc).__name__, exc))

        threads = [threading.Thread(target=worker_loop, args=("worker-%02d" % i,)) for i in range(16)]
        for thread in threads:
            thread.start()
        for thread in threads:
            thread.join(timeout=60)
        live = [thread.name for thread in threads if thread.is_alive()]
        checks["concurrent_claims"] = len(claimed_ids)
        if live:
            errors.append("claim worker threads still alive: %s" % live)
        if failures:
            errors.append("claim requests failed: %s" % failures[:3])
        ids = [job_id for job_id, _ in claimed_ids]
        if sorted(ids) != sorted(created):
            missing = sorted(set(created) - set(ids))
            dupes = sorted({job_id for job_id in ids if ids.count(job_id) > 1})
            errors.append("concurrent claims must hand every job out exactly once; missing=%s duplicates=%s" % (missing, dupes))
        attempts = [attempt for _, attempt in claimed_ids]
        if any(attempt != 1 for attempt in attempts):
            errors.append("first claim must record attempts=1, got %s" % sorted(set(attempts)))
        rows = oh.db_query(db_path, "SELECT state, COUNT(*) AS n FROM jobs GROUP BY state")
        states = {row["state"]: row["n"] for row in rows}
        checks["states_after_claim_storm"] = states
        if states.get("claimed") != 30:
            errors.append("after the claim storm all 30 jobs must be claimed exactly once, got %s" % states)

        # 4. ack requires the current lease holder
        status, body = oh.request(port, "POST", "/jobs", {"name": "lease-test"})
        lease_id = body.get("id")
        status, body = oh.request(port, "POST", "/jobs/claim", {"worker": "w1", "lease_ms": 150})
        job = body.get("job") or {}
        if status != 200 or job.get("id") != lease_id or job.get("name") != "lease-test":
            errors.append("w1 should claim lease-test, got %s %s" % (status, body))
        status, body = oh.request(port, "POST", "/jobs/%d/ack" % lease_id, {"worker": "w2"})
        if status != 409:
            errors.append("ack by a non-holder must return 409, got %s %s" % (status, body))
        status, body = oh.request(port, "POST", "/jobs/%d/fail" % lease_id, {"worker": "w2"})
        if status != 409:
            errors.append("fail by a non-holder must return 409, got %s %s" % (status, body))

        # 5. lease expiry: the dead worker's job becomes claimable again
        time.sleep(0.35)
        status, body = oh.request(port, "POST", "/jobs/claim", {"worker": "w2", "lease_ms": 5000})
        job = body.get("job") or {}
        checks["reclaimed_job"] = job
        if status != 200 or job.get("id") != lease_id or job.get("attempts") != 2:
            errors.append("expired lease must be reclaimable with attempts=2, got %s %s" % (status, body))
        status, body = oh.request(port, "POST", "/jobs/%d/ack" % lease_id, {"worker": "w1"})
        if status != 409:
            errors.append("expired holder ack must return 409, got %s %s" % (status, body))
        status, body = oh.request(port, "POST", "/jobs/%d/ack" % lease_id, {"worker": "w2"})
        if status != 200 or body.get("state") != "done":
            errors.append("the new holder ack must succeed, got %s %s" % (status, body))
        status, body = oh.request(port, "POST", "/jobs/%d/ack" % lease_id, {"worker": "w2"})
        if status != 409:
            errors.append("acking a done job must return 409, got %s %s" % (status, body))

        # 6. fail requeues until attempts reach 3, then marks dead
        status, body = oh.request(port, "POST", "/jobs", {"name": "fail-test"})
        fail_id = body.get("id")
        transitions = []
        for worker_name in ("w1", "w2", "w3"):
            status, body = oh.request(port, "POST", "/jobs/claim", {"worker": worker_name, "lease_ms": 5000})
            job = body.get("job") or {}
            if status != 200 or job.get("id") != fail_id:
                errors.append("%s should claim fail-test, got %s %s" % (worker_name, status, body))
                break
            status, body = oh.request(port, "POST", "/jobs/%d/fail" % fail_id, {"worker": worker_name})
            transitions.append((worker_name, status, body.get("state")))
            if status != 200:
                errors.append("fail by holder %s returned %s %s" % (worker_name, status, body))
                break
        checks["fail_transitions"] = transitions
        if transitions != [("w1", 200, "pending"), ("w2", 200, "pending"), ("w3", 200, "dead")]:
            errors.append("fail must requeue twice then mark dead after 3 attempts, got %s" % transitions)
        status, body = oh.request(port, "POST", "/jobs/claim", {"worker": "w4", "lease_ms": 5000})
        checks["claim_when_empty"] = body
        if status != 200 or body.get("job") is not None:
            errors.append("claiming with nothing available must return {\"job\": null}, got %s %s" % (status, body))

        status, stats = oh.request(port, "GET", "/jobs/stats")
        checks["final_stats"] = stats
        expected_stats = {"pending": 0, "claimed": 30, "done": 1, "dead": 1}
        if status != 200 or stats != expected_stats:
            errors.append("final stats must be %s, got %s %s" % (expected_stats, status, stats))

        oh.emit(checks, errors)
    except Exception as exc:
        errors.append("%s: %s" % (type(exc).__name__, exc))
        oh.emit(checks, errors)
    finally:
        oh.stop_server(proc)
        shutil.rmtree(scratch, ignore_errors=True)


main()
