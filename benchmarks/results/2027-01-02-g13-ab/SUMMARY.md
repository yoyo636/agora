| Task | Seed | Arm | Oracle pass | Clean finish | Wall (s) | Turns/iters | Tool calls | Input / Cache-read / Output tokens | Est. cost (CNY) | Stop reason |
|---|---|---:|---|---|---:|---:|---:|---|---:|---|
| g13_game_loop | 1 | Agora | PASS | yes | 137.0 | 14 | 17 | 50854 / 90624 / 12330 | 0.1092 | model finished |
| g13_game_loop | 1 | Claude Code | FAIL | yes | 294.4 | 21 | 20 | 525481 / 0 / 23664 | 0.6201 | success |
| g13_game_loop | 2 | Agora | PASS | yes | 177.5 | 20 | 19 | 104536 / 94720 / 16530 | 0.1801 | model finished |
| g13_game_loop | 2 | Claude Code | PASS | yes | 632.9 | 19 | 18 | 1025191 / 0 / 40756 | 1.1882 | success |
| g13_game_loop | 3 | Agora | PASS | yes | 253.4 | 11 | 16 | 57193 / 43520 / 24074 | 0.1578 | verified (stopped after verification plateau) |
| g13_game_loop | 3 | Claude Code | PASS | no | 900.0 | None | 37 | n/a | n/a | timed_out |

## Aggregate over 3 runs (1 tasks)

| Arm | Runs | Oracle pass (95% Wilson CI) | Clean finish | Mean wall (s) | Tool calls | Input / Cache-read / Output tokens | Est. cost (CNY) | Cost per passing task (CNY) |
|---|---:|---|---:|---:|---:|---|---:|---:|
| Agora | 3 | 3/3 (100.0%, 95% CI 43.9%–100.0%) | 3/3 (100.0%) | 189.3 | 52 | 212583 / 228864 / 52934 | 0.4472 | 0.1491 |
| Claude Code | 3 | 2/3 (66.7%, 95% CI 20.8%–93.8%) | 2/3 (66.7%) | 609.1 | 75 | 1550672 / 0 / 64420 | 1.8084 | 0.9042 |

Paired outcomes Agora vs Claude Code over 3 same-seed pairs: both pass 2, only Agora 1, only Claude Code 0, neither 0.

Cost model: input 1 / cache-read 0.1 / output 4 CNY per 1M tokens (from result metadata).
