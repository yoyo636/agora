# Backend service hardening (`--domain backend`)

Use Agora for HTTP API work where "looks like it works" is not enough: idempotent writes, concurrent requests, SQL state that must stay consistent. The `backend` domain pack injects a playbook and a verification contract into the kernel's system prompt, and preloads process/HTTP/SQLite tools.

## Prerequisites

- Python 3.9+ (the recipes and the hidden checks use only the standard library: `http.server`, `sqlite3`, `json`, `threading`).
- Any strong or medium model endpoint (OpenAI-compatible or `--protocol anthropic`).

## 1. Start from a small service

```bash
mkdir -p /tmp/agora-backend && cd /tmp/agora-backend
cat > server.py <<'PY'
import json, sqlite3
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

(Or point `--cwd` at your existing service — the recipe works the same.)

## 2. Run the hardening task

```bash
export AGORA_LLM_BASE_URL=https://your-endpoint/v1
export AGORA_LLM_API_KEY=sk-...
agora code "POST /pay must be idempotent on an Idempotency-Key header: a retried or concurrent request with the same key charges once and replays the first response; a reused key with a different body is a 409. Wrap the balance check and debit in one transaction so two concurrent debits cannot overdraw. Return JSON errors (400/409) for bad input. Verify with a real server on a fresh sqlite DB and show the transcript." \
  --cwd /tmp/agora-backend --domain backend --model your-model --verbose
```

What the domain pack adds to the loop (verbatim from `agora domains backend`):

- **Verification contract:** start the real server on a scratch database, drive it through HTTP, and assert invariants directly in the store (row counts, totals, uniqueness, status codes).
- **Playbook rules the model is held to:** reproduce the bug before editing; decide the invariant, not just the happy path; check-and-write inside one transaction (`BEGIN IMMEDIATE`, guarded `UPDATE … WHERE balance >= ?`, `busy_timeout`, WAL); idempotency = client key + `UNIQUE` constraint + `INSERT … ON CONFLICT DO NOTHING` and replay the stored response; parameterised SQL only; server-side authorisation with 404/403 instead of existence leaks; validate at the boundary and never answer bad input with a 500; cursor pagination on a total key instead of `OFFSET`; finish with a verification transcript using `ProcessStart` → `HttpRequest` → `SqliteQuery` → `ProcessStop`.

## 3. Check the result yourself

The domain pack makes the model prove the work, but you should still look:

```bash
cd /tmp/agora-backend
# replay the model's own transcript, or drive it yourself
python3 server.py &                              # if it exposes a __main__
curl -s -X POST localhost:8000/pay -H 'Idempotency-Key: k1' -d '{"account":1,"amount":5}'
curl -s -X POST localhost:8000/pay -H 'Idempotency-Key: k1' -d '{"account":1,"amount":5}'   # same response, charged once
sqlite3 app.db 'select id, balance from accounts'                                           # balance moved exactly once
kill %1
```

Two things to verify in the transcript the model prints:

1. The store was read back **after** the HTTP calls (`SqliteQuery` rows, not just status codes).
2. There is a concurrent or repeated request in the transcript, not only sequential calls.

If the answer says "done" without a transcript, re-run or ask in the same session:

```bash
agora code --resume <session-id> "Show the verification transcript again: process start, two identical POSTs, a concurrent pair, and the rows read back from sqlite." --cwd /tmp/agora-backend --domain backend
```

## Cost and safety knobs

```bash
agora code "<task>" --cwd /tmp/agora-backend --domain backend \
  --prices 1,0.1,4 --max-cost 0.30
```

- `--prices` (CNY per 1M tokens: input, cache-read, output) prints `usage: … est_cost=¥…` at the end.
- `--max-cost` stops before starting new tool work once the running estimate reaches the cap, with `reason=cost budget reached`.
- On Anthropic-protocol endpoints Agora sends prompt-cache breakpoints automatically, so the fixed system prompt + tool schemas are billed at cache-read rates from the second turn.
- The workspace is snapshotted before the run; if the model paints you into a corner, `agora rollback <session-id> --cwd /tmp/agora-backend` restores it.

## Why this domain exists

The `backend` pack encodes the failure modes that actually bite in API work: autocommit read-then-write races, retries that double-charge, `OFFSET` pagination that skips rows, and 500s on malformed JSON. See `docs/BENCHMARKS.md` for the paired same-model runs on this domain, and `agora domains backend` for the full text the model receives.
