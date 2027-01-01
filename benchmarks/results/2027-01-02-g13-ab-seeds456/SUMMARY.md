| Task | Seed | Arm | Oracle pass | Clean finish | Wall (s) | Turns/iters | Tool calls | Input / Cache-read / Output tokens | Est. cost (CNY) | Stop reason |
|---|---|---:|---|---|---:|---:|---:|---|---:|---|
| g13_game_loop | 4 | Agora | PASS | yes | 163.2 | 18 | 26 | 87810 / 123392 / 15787 | 0.1633 | model finished |
| g13_game_loop | 4 | Claude Code | PASS | yes | 409.2 | 20 | 19 | 642868 / 0 / 31271 | 0.7680 | success |
| g13_game_loop | 5 | Agora | PASS | yes | 140.9 | 12 | 17 | 57880 / 72704 / 13734 | 0.1201 | model finished |
| g13_game_loop | 5 | Claude Code | PASS | yes | 342.1 | 23 | 22 | 781780 / 0 / 32889 | 0.9133 | success |
| g13_game_loop | 6 | Agora | PASS | yes | 211.5 | 20 | 24 | 112241 / 121344 / 16773 | 0.1915 | model finished |
| g13_game_loop | 6 | Claude Code | PASS | no | 900.0 | None | 53 | n/a | n/a | timed_out |

## Aggregate over 3 runs (1 tasks)

| Arm | Runs | Oracle pass (95% Wilson CI) | Clean finish | Mean wall (s) | Tool calls | Input / Cache-read / Output tokens | Est. cost (CNY) | Cost per passing task (CNY) |
|---|---:|---|---:|---:|---:|---|---:|---:|
| Agora | 3 | 3/3 (100.0%, 95% CI 43.9%–100.0%) | 3/3 (100.0%) | 171.9 | 67 | 257931 / 317440 / 46294 | 0.4749 | 0.1583 |
| Claude Code | 3 | 3/3 (100.0%, 95% CI 43.9%–100.0%) | 2/3 (66.7%) | 550.4 | 94 | 1424648 / 0 / 64160 | 1.6813 | 0.5604 |

Paired outcomes Agora vs Claude Code over 3 same-seed pairs: both pass 3, only Agora 0, only Claude Code 0, neither 0.

Cost model: input 1 / cache-read 0.1 / output 4 CNY per 1M tokens (from result metadata).
