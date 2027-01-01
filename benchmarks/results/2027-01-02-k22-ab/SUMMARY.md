| Task | Seed | Arm | Oracle pass | Clean finish | Wall (s) | Turns/iters | Tool calls | Input / Cache-read / Output tokens | Est. cost (CNY) | Stop reason |
|---|---|---:|---|---|---:|---:|---:|---|---:|---|
| k22_basic_webhook_relay | 1 | Agora | FAIL | yes | 117.7 | 11 | 15 | 45205 / 54272 / 12764 | 0.1017 | verified (stopped after verification plateau) |
| k22_basic_webhook_relay | 1 | Claude Code | PASS | yes | 200.3 | 10 | 9 | 315614 / 0 / 16162 | 0.3803 | success |
| k22_basic_webhook_relay | 2 | Agora | PASS | yes | 119.8 | 9 | 16 | 44341 / 31232 / 11605 | 0.0939 | model finished |
| k22_basic_webhook_relay | 2 | Claude Code | PASS | yes | 201.8 | 11 | 10 | 319570 / 0 / 15473 | 0.3815 | success |
| k22_basic_webhook_relay | 3 | Agora | PASS | yes | 123.2 | 10 | 14 | 44180 / 41472 / 10800 | 0.0915 | verified (stopped after verification plateau) |
| k22_basic_webhook_relay | 3 | Claude Code | FAIL | yes | 215.6 | 11 | 10 | 340228 / 0 / 18705 | 0.4150 | success |

## Aggregate over 3 runs (1 tasks)

| Arm | Runs | Oracle pass (95% Wilson CI) | Clean finish | Mean wall (s) | Tool calls | Input / Cache-read / Output tokens | Est. cost (CNY) | Cost per passing task (CNY) |
|---|---:|---|---:|---:|---:|---|---:|---:|
| Agora | 3 | 2/3 (66.7%, 95% CI 20.8%–93.8%) | 3/3 (100.0%) | 120.2 | 45 | 133726 / 126976 / 35169 | 0.2871 | 0.1435 |
| Claude Code | 3 | 2/3 (66.7%, 95% CI 20.8%–93.8%) | 3/3 (100.0%) | 205.9 | 29 | 975412 / 0 / 50340 | 1.1768 | 0.5884 |

Paired outcomes Agora vs Claude Code over 3 same-seed pairs: both pass 1, only Agora 1, only Claude Code 1, neither 0.

Cost model: input 1 / cache-read 0.1 / output 4 CNY per 1M tokens (from result metadata).
