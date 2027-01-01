| Task | Seed | Arm | Oracle pass | Clean finish | Wall (s) | Turns/iters | Tool calls | Input / Cache-read / Output tokens | Est. cost (CNY) | Stop reason |
|---|---|---:|---|---|---:|---:|---:|---|---:|---|
| b16_stack_with_bore | 1 | Agora | PASS | yes | 143.2 | 15 | 15 | 87307 / 70144 / 13825 | 0.1496 | verified (stopped after verification plateau) |
| b16_stack_with_bore | 1 | Claude Code | PASS | yes | 153.7 | 14 | 13 | 292436 / 0 / 14308 | 0.3497 | success |
| b16_stack_with_bore | 2 | Agora | PASS | yes | 170.2 | 25 | 24 | 160799 / 194048 / 11736 | 0.2271 | model finished |
| b16_stack_with_bore | 2 | Claude Code | PASS | yes | 224.3 | 17 | 16 | 562806 / 0 / 17564 | 0.6331 | success |
| b16_stack_with_bore | 3 | Agora | PASS | yes | 149.3 | 18 | 18 | 105298 / 128000 / 12119 | 0.1666 | model finished |
| b16_stack_with_bore | 3 | Claude Code | PASS | yes | 349.0 | 30 | 29 | 686153 / 0 / 28869 | 0.8016 | success |

## Aggregate over 3 runs (1 tasks)

| Arm | Runs | Oracle pass (95% Wilson CI) | Clean finish | Mean wall (s) | Tool calls | Input / Cache-read / Output tokens | Est. cost (CNY) | Cost per passing task (CNY) |
|---|---:|---|---:|---:|---:|---|---:|---:|
| Agora | 3 | 3/3 (100.0%, 95% CI 43.9%–100.0%) | 3/3 (100.0%) | 154.2 | 57 | 353404 / 392192 / 37680 | 0.5433 | 0.1811 |
| Claude Code | 3 | 3/3 (100.0%, 95% CI 43.9%–100.0%) | 3/3 (100.0%) | 242.3 | 58 | 1541395 / 0 / 60741 | 1.7844 | 0.5948 |

Paired outcomes Agora vs Claude Code over 3 same-seed pairs: both pass 3, only Agora 0, only Claude Code 0, neither 0.

Cost model: input 1 / cache-read 0.1 / output 4 CNY per 1M tokens (from result metadata).
