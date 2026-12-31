# Backend service hardening (`--domain backend`)

Reproduce a double-charge + concurrent-overdraw bug in a small stdlib HTTP service, then have `agora code --domain backend` fix it and **prove** the fix over real HTTP with SQLite read-back — not just a compile check.

## Verified environment

- macOS (Apple silicon), Python 3.13.12 (the service and repro use only the stdlib: `http.server`, `sqlite3`, `json`, `threading`; Python 3.9+ should work).
- Live run: `sensenova-6.9-flash`, `--protocol anthropic --think-budget 8000`, `--model-tier auto` → `medium` (18 active tools incl. `TestRun`, `MultiEdit`, `HttpBatch`, `HttpRequest`, `SqliteQuery`), prices `1,0.1,4`, `--max-iterations 50`. Date 2026-12-31.
- Both the bug reproduction and the agent run below were executed on this machine; real outputs are quoted.
- Expected verification signal: after the last edit the transcript shows `ProcessStart` (fresh DB) → `HttpBatch` / `HttpRequest` (including the retried & concurrent calls) → `SqliteQuery` rows → `ProcessStop`, and the session ends `ok=True reason=verified (stopped after verification plateau)` (or `model finished`) with the SQLite state matching the invariants.

## 1. Start from a buggy service

```bash
mkdir -p /tmp/agora-backend && cd /tmp/agora-backend
cat > server.py <<'PY'
import json, sqlite3, time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

DB = "app.db"

def init():
    conn = sqlite3.connect(DB)
    conn.execute("CREATE TABLE IF NOT EXISTS accounts (id INTEGER PRIMARY KEY, balance INTEGER NOT NULL)")
    conn.execute("CREATE TABLE IF NOT EXISTS payments (id INTEGER PRIMARY KEY, account INTEGER, amount INTEGER)")
    conn.execute("INSERT OR IGNORE INTO accounts (id, balance) VALUES (1, 100)")
    conn.commit()

# Deliberately imperfect starter: no idempotency key, read-check-write outside a transaction.
def handle_pay(conn, account_id, amount):
    row = conn.execute("SELECT balance FROM accounts WHERE id=?", (account_id,)).fetchone()
    if row is None or row[0] < amount:
        return 400, {"error": "insufficient"}
    time.sleep(0.15)  # stands in for a slow downstream call between read and write
    conn.execute("UPDATE accounts SET balance = balance - ? WHERE id = ?", (amount, account_id))
    conn.execute("INSERT INTO payments (account, amount) VALUES (?, ?)", (account_id, amount))
    conn.commit()
    return 200, {"ok": True}

class Handler(BaseHTTPRequestHandler):
    def do_POST(self):
        if self.path != "/pay":
            return self._send(404, {"error": "not found"})
        try:
            body = json.loads(self.rfile.read(int(self.headers.get("Content-Length") or 0)) or b"{}")
            account_id, amount = int(body["account"]), int(body["amount"])
        except (ValueError, KeyError, TypeError):
            return self._send(400, {"error": "bad request"})
        conn = sqlite3.connect(DB)
        try:
            status, data = handle_pay(conn, account_id, amount)
        finally:
            conn.close()
        self._send(status, data)

    def _send(self, status, data):
        raw = json.dumps(data).encode()
        self.send_response(status)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(raw)))
        self.end_headers()
        self.wfile.write(raw)

if __name__ == "__main__":
    init()
    ThreadingHTTPServer(("127.0.0.1", 8000), Handler).serve_forever()
PY
```

(Or point `--cwd` at your existing service.) In another terminal start it once: `python3 server.py`.

## 2. Reproduce the race and the double charge (before asking the agent)

```bash
python3 - <<'PY'
import json, sqlite3, threading, urllib.request, urllib.error

def pay(key, amount):
    req = urllib.request.Request(
        "http://127.0.0.1:8000/pay",
        data=json.dumps({"account": 1, "amount": amount}).encode(),
        headers={"Content-Type": "application/json", "Idempotency-Key": key},
    )
    try:
        with urllib.request.urlopen(req) as r:
            return r.status, r.read().decode()
    except urllib.error.HTTPError as e:
        return e.code, e.read().decode()

def state():
    c = sqlite3.connect("app.db")
    bal = c.execute("select balance from accounts where id=1").fetchone()[0]
    cnt, tot = c.execute("select count(*), coalesce(sum(amount),0) from payments").fetchone()
    return bal, cnt, tot

print("A) retry with the same Idempotency-Key:")
print("  first :", pay("k1", 5))
print("  retry :", pay("k1", 5))
print("  db    : balance=%d payments=%d total=%d" % state())

b = threading.Barrier(2)
res = []
def worker(key):
    b.wait()
    res.append(pay(key, 70))
ts = [threading.Thread(target=worker, args=(k,)) for k in ("a", "b")]
[t.start() for t in ts]; [t.join() for t in ts]
print("B) two concurrent payments of 70:")
for r in sorted(res):
    print("  ->", r)
print("  db    : balance=%d payments=%d total=%d" % state())
PY
```

Observed on a fresh `app.db` (started balance 100):

```
A) retry with the same Idempotency-Key:
  first : (200, '{"ok": true}')
  retry : (200, '{"ok": true}')
  db    : balance=90 payments=2 total=10
B) two concurrent payments of 70:
  -> (200, '{"ok": true}')
  -> (200, '{"ok": true}')
  db    : balance=-50 payments=4 total=150
```

Both payments succeeded against a balance of 90 and the account ended at **-50**: the check and the debit are not atomic, the `Idempotency-Key` header is ignored, and nothing tells the client. That is the bug to hand to the agent. (If your run differs slightly, delete `app.db` and restart the server first.)

## 3. Run the hardening task

```bash
export AGORA_LLM_BASE_URL=https://token.sensenova.cn
export AGORA_LLM_API_KEY=sk-...
agora code "POST /pay is supposed to be safe for retries and concurrency, but it is not. Reproduce the bugs first: (1) a retried request with the same Idempotency-Key header charges twice; (2) two concurrent payments can overdraw the account. Then fix server.py so that: a retried or concurrent request with the same Idempotency-Key charges once, replays the first response, and returns 409 if the same key is reused with a different body; the balance check and debit happen in one transaction so concurrent debits cannot overdraw (the second must fail with 400); validate input and return JSON errors (400/409). Prove the fix against a real server: start it on a fresh sqlite database, send the repeated and concurrent requests over HTTP, and read the rows back from sqlite to show balance and payment counts." \
  --cwd /tmp/agora-backend --domain backend --model sensenova-6.9-flash \
  --protocol anthropic --think-budget 8000 --prices 1,0.1,4 --max-iterations 50 --verbose
```

What the domain pack adds to the loop (verbatim from `agora domains backend`):

- **Verification contract:** start the real server on a scratch database, drive it through HTTP, and assert invariants directly in the store (row counts, totals, uniqueness, status codes).
- **Playbook rules the model is held to:** reproduce the bug before editing; decide the invariant, not just the happy path; check-and-write inside one transaction (`BEGIN IMMEDIATE`, guarded `UPDATE … WHERE balance >= ?`, `busy_timeout`, WAL); idempotency = client key + `UNIQUE` constraint + `INSERT … ON CONFLICT DO NOTHING` and replay the stored response; parameterised SQL only; server-side authorisation with 404/403 instead of existence leaks; validate at the boundary and never answer bad input with a 500; cursor pagination on a total key instead of `OFFSET`; finish with a verification transcript using `ProcessStart` → `HttpRequest` → `SqliteQuery` → `ProcessStop`.
- **Tools the medium profile preloads for this pack** (`agora model-tier x --model-tier medium --domain backend`): `ProcessStart`, `ProcessLogs`, `ProcessStop`, `HttpRequest`, `HttpBatch`, `SqliteQuery`, `TestRun`, `SyntaxCheck`, `MultiEdit`, `ViewImage` (18 active tools; the rest stay reachable through `ToolLoad`).
- **Domain evidence gate:** for `--domain backend`, a plain `Bash` exit 0 (for example `python -m py_compile server.py`) after the last edit is **not** accepted as proof. One of `HttpRequest` / `HttpBatch` / `SqliteQuery` / `TestRun` must succeed after the last edit, otherwise the kernel keeps nudging (or ends `ok=False` with the exact gap).

## 4. Measured on this recipe (live runs, 2026-12-31)

| Run | Iterations / tools | Estimated cost | Ending | Post-edit proof in the transcript |
|---|---|---:|---|---|
| Before the domain evidence gate | 15 / 16 | ¥0.0975 | `ok=True reason=verified (stopped after verification plateau)` | only `Bash` (`py_compile` + `ls`) and `ProcessStart`/`Stop` — no HTTP or SQLite check after the edit (the fix itself passed the independent check in §5) |
| After the gate | 21 / 25 | ¥0.1212 | `ok=True reason=verified (stopped after verification plateau)` | `ProcessStart` on a fresh `/tmp/verify.db` → `HttpBatch` 11 requests (`200`×5, `409`×1, `400`×4, `404`×1) → `SqliteQuery` (`balance: 5, payment_rows: 3, total_debited: 95, keys: 3`) → `ProcessStop` |

The first run exposed a real trust bug: "verified" after a syntax check. The gate added on the same day made the second run perform the contract's HTTP + SQLite proof before it was allowed to stop; its final summary no longer claims Bash as verification. In both runs the agent reproduced the double charge and overdraw with `ProcessStart` / `HttpBatch` / `SqliteQuery` before touching `server.py` (the second run used a copied workspace in `/tmp/repro1` and port `8111` because port 8000 was occupied by the recipe's own server).

## 5. Check the result yourself

Do not trust the summary — replay the test yourself:

```bash
cd /tmp/agora-backend && rm -f app.db
python3 server.py &
sleep 0.5
python3 - <<'PY'
import json, sqlite3, threading, urllib.request, urllib.error

def pay(key, amount, body=None):
    headers = {"Content-Type": "application/json"}
    if key:
        headers["Idempotency-Key"] = key
    req = urllib.request.Request(
        "http://127.0.0.1:8000/pay",
        data=json.dumps(body if body is not None else {"account": 1, "amount": amount}).encode(),
        headers=headers,
    )
    try:
        with urllib.request.urlopen(req) as r:
            return r.status, r.read().decode()
    except urllib.error.HTTPError as e:
        return e.code, e.read().decode()

print("retry same key :", pay("k1", 5), pay("k1", 5))
print("key + new body :", pay("k1", 7))
b = threading.Barrier(2)
out = []
def worker(k):
    b.wait(); out.append(pay(k, 70))
ts = [threading.Thread(target=worker, args=(k,)) for k in ("ka", "kb")]
[t.start() for t in ts]; [t.join() for t in ts]
print("concurrent 70s :", sorted(out))
c = sqlite3.connect("app.db")
print("db             :", c.execute("select balance from accounts where id=1").fetchone(),
      c.execute("select count(*), coalesce(sum(amount),0) from payments").fetchone())
PY
```

What a correct fix produced here:

```
retry same key : (200, '{"ok": true, "account": 1, "amount": 5}') (200, '{"ok": true, "account": 1, "amount": 5}')
key + new body : (409, '{"error": "idempotency key reused with a different request body"}')
concurrent 70s : [(200, '{"ok": true, "account": 1, "amount": 70}'), (400, '{"error": "insufficient funds"}')]
db             : (25,) (2, 75)
```

Invariants to check: the retried key returns the **first response** and moves the balance once; the reused key with a different body is 409; of two concurrent 70s only one succeeds (balance 95 → 25, never negative); the `payments` table has exactly two rows totalling 75. Read the rows back from SQLite, not just HTTP status codes.

If the summary says "verified" without an HTTP/SQLite transcript, continue the session and ask for it:

```bash
agora code --resume <session-id> "Show the verification transcript again: start the server on a fresh database, send the repeated and concurrent POSTs, and read balance and payment rows back from sqlite." --cwd /tmp/agora-backend --domain backend
```

## Cost and safety knobs

```bash
agora code "<task>" --cwd /tmp/agora-backend --domain backend \
  --prices 1,0.1,4 --max-cost 0.30
```

- `--prices` (CNY per 1M tokens: input, cache-read, output) prints `usage: … est_cost=¥…` at the end.
- `--max-cost` stops before starting new tool work once the running estimate reaches the cap, with `reason=cost budget reached`.
- On Anthropic-protocol endpoints Agora sends prompt-cache breakpoints automatically, so the fixed system prompt + tool schemas are billed at cache-read rates from the second turn.
- The workspace is snapshotted before the run; `agora rollback <session-id> --cwd /tmp/agora-backend` restores it if a run paints you into a corner.

## Troubleshooting

- `Address already in use`: an earlier `python3 server.py` is still running; stop it or use another port and adjust the URLs.
- `Error: This command is destructive and was not authorised. Call Talos …`: the starter's `rm -f app.db` needs a bronze seal; let the model call `Talos`, or reset the database yourself between runs.
- A summary that claims verification after only `py_compile`/`ls`: that is the domain evidence gate doing its job — resume the session or check the transcript yourself as in §5.

## Why this domain exists

The `backend` pack encodes the failure modes that actually bite in API work: autocommit read-then-write races, retries that double-charge, `OFFSET` pagination that skips rows, and 500s on malformed JSON. See `docs/BENCHMARKS.md` for the paired same-model runs on this domain, and `agora domains backend` for the full text the model receives.
