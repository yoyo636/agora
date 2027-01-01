# Live compaction + cross-session recovery — `k20_multi_api_project` (2027-01-02)

Script: `benchmarks/compaction_recovery.py` (Agora arm only; Claude Code's compaction
threshold cannot be pinned to the same budget). Protocol: `sensenova-6.9-flash`,
anthropic protocol, think budget 8000, max out 16384, `--model-tier auto`,
`--max-iterations 60`, prices ¥1 / ¥0.1 / ¥4 per 1M. Baseline: the full-context
Agora runs in `results/2027-01-02-non-ceiling-ab/k20_multi_api_project.json`
(same task, seeds 1,2,3, `--context-tokens 200000`, compactions=0).

## Phase A — live compaction (`--context-tokens 32000`, 3 seeds)

| Seed | Compactions | Oracle | Wall (s) | Cost (CNY) | Baseline wall / cost |
|---:|---:|---|---:|---:|---|
| 1 | 1 | PASS | 98.3 | 0.1048 | 100.4 / 0.0820 |
| 2 | 1 | PASS | 86.4 | 0.0893 | 86.6 / 0.0835 |
| 3 | 2 | PASS | 118.2 | 0.0972 | 97.6 / 0.0887 |
| mean | 1.33 | 3/3 | 101.0 | 0.0971 | 94.9 / 0.0847 |

Compaction fired 1–2 times per run and correctness held: **3/3 oracle pass**.
Overhead vs the full-context baseline: +6.4% mean wall, +14.6% estimated cost.
Calibration note: 24,000 was too tight — the agent thrashed (59 Reads, hit the
900 s wall without finishing); 32,000 compacts late and rarely, which is the
intended regime.

## Phase B — cross-session recovery (kill at 45 s, then `--resume`, 3 seeds)

| Seed | Killed at | Resume wall (s) | Total wall (s) | Oracle | Cost (CNY) |
|---:|---:|---:|---:|---|---:|
| 1 | 45 s | 52.7 | 97.7 | PASS | 0.1056 |
| 2 | 45 s | 94.2 | 139.2 | PASS | 0.0964 |
| 3 | 45 s | 109.3 | 154.3 | PASS | 0.1184 |
| mean | | 85.4 | 130.4 | 3/3 | 0.1068 |

Every interrupted session was resumed from its `sessions/<id>.jsonl` and went on
to complete the task: **3/3 oracle pass**. The interruption + resume premium vs
the uninterrupted baseline is +37% total wall and +26% estimated cost — the task
is recovered, not restarted from scratch.

## Honest caveats

- Single task (`k20`), three seeds, Agora arm only — no cross-agent claim.
- Phase A's budget (32,000) was chosen by probe to trigger 1–2 compactions; a
  harsher budget changes behaviour qualitatively (thrashing, not graceful loss).
- Phase B kills at a fixed 45 s wall clock, so the interruption point varies by
  run; the premium mixes "lost work" with "resume context re-reading".
