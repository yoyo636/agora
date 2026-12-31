# Prompt footprint: fixed per-turn input before any task content

Command: `python3 benchmarks/prompt_footprint.py --model sensenova-6.9-flash --out benchmarks/results/2027-01-01-prompt-footprint`

Both CLIs ran once on the same task prompt against a local stub (`127.0.0.1`) that records the
first request body and immediately answers HTTP 400. No model is called, so this run costs ¥0
and the counts are deterministic across repeats. Token figures are `ceil(chars/4)` estimates;
the raw character/byte counts are exact.

| Metric | Agora 0.2.1 | Claude Code 2.1.178 | Ratio |
|---|---:|---:|---:|
| Main-turn request body | 12,420 B | 93,497 B | 7.5× smaller |
| System prompt | 4,025 chars ≈ 1,007 tok | 5,942 chars ≈ 1,486 tok | 1.5× smaller |
| Tools declared | 17 | 26 | — |
| Tool schemas | ≈ 1,969 tok | ≈ 20,261 tok | 10.3× smaller |
| Fixed overhead per turn (system + tools) | ≈ 2,976 tok | ≈ 21,747 tok | 7.3× smaller |
| `cache_control` markers | 3 | 3 | same |
| Requests before first turn | 1 | 2 (extra 2,275 B, tool-less) | — |
| Time to first request | 0.25 s | 0.25 s | — |

Per-session fixed input at ¥1 / ¥0.1 per 1M input / cache-read tokens (one uncached first turn
plus 19 cached turns): Agora ≈ ¥0.0086, Claude Code ≈ ¥0.0630 — 7.3× cheaper fixed overhead
even when both arms use prompt caching.
