| Task | Seed | Arm | Oracle pass | Clean finish | Wall (s) | Turns/iters | Tool calls | Input / Cache-read / Output tokens | Est. cost (CNY) | Stop reason |
|---|---|---:|---|---|---:|---:|---:|---|---:|---|
| g13_game_loop | 10 | Agora | PASS | yes | 189.1 | 15 | 18 | 97356 / 90112 / 16499 | 0.1724 | model finished |
| g13_game_loop | 10 | Claude Code | PASS | yes | 439.7 | 10 | 9 | 402453 / 0 / 34586 | 0.5408 | success |
| g13_game_loop | 11 | Agora | PASS | yes | 112.5 | 12 | 15 | 54533 / 60416 / 11033 | 0.1047 | model finished |
| g13_game_loop | 11 | Claude Code | PASS | yes | 329.1 | 19 | 18 | 537160 / 0 / 26362 | 0.6426 | success |
| g13_game_loop | 12 | Agora | PASS | yes | 161.7 | 14 | 17 | 69654 / 83456 / 14243 | 0.1350 | model finished |
| g13_game_loop | 12 | Claude Code | PASS | yes | 579.1 | 28 | 27 | 1052440 / 0 / 28759 | 1.1675 | success |

## Aggregate over 3 runs (1 tasks)

| Arm | Runs | Oracle pass (95% Wilson CI) | Clean finish | Mean wall (s) | Tool calls | Input / Cache-read / Output tokens | Est. cost (CNY) | Cost per passing task (CNY) |
|---|---:|---|---:|---:|---:|---|---:|---:|
| Agora | 3 | 3/3 (100.0%, 95% CI 43.9%–100.0%) | 3/3 (100.0%) | 154.4 | 50 | 221543 / 233984 / 41775 | 0.4120 | 0.1373 |
| Claude Code | 3 | 3/3 (100.0%, 95% CI 43.9%–100.0%) | 3/3 (100.0%) | 449.3 | 54 | 1992053 / 0 / 89707 | 2.3509 | 0.7836 |

Paired outcomes Agora vs Claude Code over 3 same-seed pairs: both pass 3, only Agora 0, only Claude Code 0, neither 0.

Cost model: input 1 / cache-read 0.1 / output 4 CNY per 1M tokens (from result metadata).
