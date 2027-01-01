| Task | Seed | Arm | Oracle pass | Clean finish | Wall (s) | Turns/iters | Tool calls | Input / Cache-read / Output tokens | Est. cost (CNY) | Stop reason |
|---|---|---:|---|---|---:|---:|---:|---|---:|---|
| b16_stack_with_bore | 1 | Agora | PASS | yes | 385.8 | 24 | 22 | 140302 / 192000 / 21373 | 0.2450 | model finished |
| b16_stack_with_bore | 1 | Claude Code | PASS | yes | 357.2 | 24 | 23 | 518091 / 0 / 15714 | 0.5809 | success |
| b16_stack_with_bore | 2 | Agora | FAIL | yes | 174.3 | 21 | 20 | 102985 / 122880 / 14669 | 0.1739 | model finished |
| b16_stack_with_bore | 2 | Claude Code | PASS | yes | 192.9 | 13 | 12 | 348096 / 0 / 14805 | 0.4073 | success |
| b16_stack_with_bore | 3 | Agora | FAIL | yes | 61.0 | 6 | 6 | 24050 / 12800 / 4949 | 0.0451 | verified (stopped after verification plateau) |
| b16_stack_with_bore | 3 | Claude Code | PASS | yes | 153.0 | 13 | 12 | 350812 / 0 / 14951 | 0.4106 | success |

## Aggregate over 3 runs (1 tasks)

| Arm | Runs | Oracle pass (95% Wilson CI) | Clean finish | Mean wall (s) | Tool calls | Input / Cache-read / Output tokens | Est. cost (CNY) | Cost per passing task (CNY) |
|---|---:|---|---:|---:|---:|---|---:|---:|
| Agora | 3 | 1/3 (33.3%, 95% CI 6.2%–79.2%) | 3/3 (100.0%) | 207.0 | 48 | 267337 / 327680 / 40991 | 0.4641 | 0.4641 |
| Claude Code | 3 | 3/3 (100.0%, 95% CI 43.9%–100.0%) | 3/3 (100.0%) | 234.4 | 47 | 1216999 / 0 / 45470 | 1.3989 | 0.4663 |

Paired outcomes Agora vs Claude Code over 3 same-seed pairs: both pass 1, only Agora 0, only Claude Code 2, neither 0.

Cost model: input 1 / cache-read 0.1 / output 4 CNY per 1M tokens (from result metadata).
