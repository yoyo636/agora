| Task | Seed | Arm | Oracle pass | Clean finish | Wall (s) | Turns/iters | Tool calls | Input / Cache-read / Output tokens | Est. cost (CNY) | Stop reason |
|---|---|---:|---|---|---:|---:|---:|---|---:|---|
| b16_stack_with_bore | 1 | Agora | PASS | yes | 65.7 | 9 | 10 | 43436 / 22016 / 4902 | 0.0652 | model finished |
| b16_stack_with_bore | 2 | Agora | PASS | yes | 129.8 | 15 | 15 | 74120 / 77312 / 10274 | 0.1229 | model finished |
| b16_stack_with_bore | 3 | Agora | PASS | yes | 220.1 | 22 | 21 | 113268 / 154624 / 17399 | 0.1983 | model finished |

## Aggregate over 3 runs (1 tasks)

| Arm | Runs | Oracle pass (95% Wilson CI) | Clean finish | Mean wall (s) | Tool calls | Input / Cache-read / Output tokens | Est. cost (CNY) | Cost per passing task (CNY) |
|---|---:|---|---:|---:|---:|---|---:|---:|
| Agora | 3 | 3/3 (100.0%, 95% CI 43.9%–100.0%) | 3/3 (100.0%) | 138.5 | 46 | 230824 / 253952 / 32575 | 0.3865 | 0.1288 |

Cost model: input 1 / cache-read 0.1 / output 4 CNY per 1M tokens (from result metadata).
