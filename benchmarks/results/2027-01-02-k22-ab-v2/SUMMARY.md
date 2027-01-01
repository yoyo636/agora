| Task | Seed | Arm | Oracle pass | Clean finish | Wall (s) | Turns/iters | Tool calls | Input / Cache-read / Output tokens | Est. cost (CNY) | Stop reason |
|---|---|---:|---|---|---:|---:|---:|---|---:|---|
| k22_basic_webhook_relay | 1 | Agora | PASS | yes | 107.4 | 10 | 11 | 44587 / 44032 / 10891 | 0.0926 | model finished |
| k22_basic_webhook_relay | 1 | Claude Code | PASS | yes | 272.5 | 14 | 13 | 372582 / 0 / 23995 | 0.4686 | success |
| k22_basic_webhook_relay | 2 | Agora | PASS | yes | 143.2 | 10 | 13 | 53563 / 38912 / 13320 | 0.1107 | model finished |
| k22_basic_webhook_relay | 2 | Claude Code | PASS | yes | 163.5 | 14 | 13 | 293227 / 0 / 16950 | 0.3610 | success |
| k22_basic_webhook_relay | 3 | Agora | PASS | yes | 184.1 | 18 | 26 | 73149 / 131072 / 14754 | 0.1453 | verified (stopped after verification plateau) |
| k22_basic_webhook_relay | 3 | Claude Code | PASS | yes | 306.6 | 11 | 10 | 338784 / 0 / 25805 | 0.4420 | success |

## Aggregate over 3 runs (1 tasks)

| Arm | Runs | Oracle pass (95% Wilson CI) | Clean finish | Mean wall (s) | Tool calls | Input / Cache-read / Output tokens | Est. cost (CNY) | Cost per passing task (CNY) |
|---|---:|---|---:|---:|---:|---|---:|---:|
| Agora | 3 | 3/3 (100.0%, 95% CI 43.9%–100.0%) | 3/3 (100.0%) | 144.9 | 50 | 171299 / 214016 / 38965 | 0.3486 | 0.1162 |
| Claude Code | 3 | 3/3 (100.0%, 95% CI 43.9%–100.0%) | 3/3 (100.0%) | 247.5 | 36 | 1004593 / 0 / 66750 | 1.2716 | 0.4239 |

Paired outcomes Agora vs Claude Code over 3 same-seed pairs: both pass 3, only Agora 0, only Claude Code 0, neither 0.

Cost model: input 1 / cache-read 0.1 / output 4 CNY per 1M tokens (from result metadata).
