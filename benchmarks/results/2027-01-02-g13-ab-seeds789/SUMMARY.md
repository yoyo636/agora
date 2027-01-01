| Task | Seed | Arm | Oracle pass | Clean finish | Wall (s) | Turns/iters | Tool calls | Input / Cache-read / Output tokens | Est. cost (CNY) | Stop reason |
|---|---|---:|---|---|---:|---:|---:|---|---:|---|
| g13_game_loop | 7 | Agora | PASS | yes | 168.7 | 13 | 16 | 94315 / 57856 / 15955 | 0.1639 | model finished |
| g13_game_loop | 7 | Claude Code | PASS | yes | 702.1 | 35 | 34 | 1452605 / 0 / 44822 | 1.6319 | success |
| g13_game_loop | 8 | Agora | PASS | yes | 156.2 | 12 | 16 | 87627 / 37376 / 14501 | 0.1494 | model finished |
| g13_game_loop | 8 | Claude Code | PASS | yes | 627.0 | 38 | 37 | 1512765 / 0 / 47317 | 1.7020 | success |
| g13_game_loop | 9 | Agora | PASS | yes | 217.8 | 23 | 21 | 150589 / 166912 / 18249 | 0.2403 | model finished |
| g13_game_loop | 9 | Claude Code | PASS | no | 900.0 | None | 37 | n/a | n/a | timed_out |

## Aggregate over 3 runs (1 tasks)

| Arm | Runs | Oracle pass (95% Wilson CI) | Clean finish | Mean wall (s) | Tool calls | Input / Cache-read / Output tokens | Est. cost (CNY) | Cost per passing task (CNY) |
|---|---:|---|---:|---:|---:|---|---:|---:|
| Agora | 3 | 3/3 (100.0%, 95% CI 43.9%–100.0%) | 3/3 (100.0%) | 180.9 | 53 | 332531 / 262144 / 48705 | 0.5536 | 0.1845 |
| Claude Code | 3 | 3/3 (100.0%, 95% CI 43.9%–100.0%) | 2/3 (66.7%) | 743.0 | 108 | 2965370 / 0 / 92139 | 3.3339 | 1.1113 |

Paired outcomes Agora vs Claude Code over 3 same-seed pairs: both pass 3, only Agora 0, only Claude Code 0, neither 0.

Cost model: input 1 / cache-read 0.1 / output 4 CNY per 1M tokens (from result metadata).
