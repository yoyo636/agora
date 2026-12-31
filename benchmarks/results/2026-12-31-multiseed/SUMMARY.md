| Task | Seed | Arm | Oracle pass | Clean finish | Wall (s) | Turns/iters | Tool calls | Input / Cache-read / Output tokens | Est. cost (CNY) | Stop reason |
|---|---|---:|---|---|---:|---:|---:|---|---:|---|
| b02_manifold_cup | 1 | Agora | PASS | yes | 148.1 | 11 | 10 | 35924 / 37376 / 4099 | 0.0561 | model finished |
| b02_manifold_cup | 1 | Claude Code | PASS | yes | 504.7 | 16 | 15 | 626781 / 0 / 25677 | 0.7295 | success |
| b02_manifold_cup | 2 | Agora | PASS | yes | 101.6 | 6 | 6 | 19985 / 12288 / 2714 | 0.0321 | model finished |
| b02_manifold_cup | 2 | Claude Code | PASS | yes | 549.3 | 23 | 22 | 791713 / 0 / 26146 | 0.8963 | success |
| b02_manifold_cup | 3 | Agora | PASS | yes | 104.6 | 7 | 8 | 25141 / 17408 / 4056 | 0.0431 | model finished |
| b02_manifold_cup | 3 | Claude Code | PASS | yes | 217.1 | 11 | 10 | 359969 / 0 / 14425 | 0.4177 | success |
| g02_asset_pipeline | 1 | Agora | PASS | yes | 76.3 | 11 | 11 | 31889 / 30208 / 2397 | 0.0445 | model finished |
| g02_asset_pipeline | 1 | Claude Code | PASS | yes | 71.4 | 6 | 5 | 136285 / 0 / 2382 | 0.1458 | success |
| g02_asset_pipeline | 2 | Agora | PASS | yes | 70.2 | 13 | 14 | 48497 / 43520 / 3254 | 0.0659 | model finished |
| g02_asset_pipeline | 2 | Claude Code | PASS | yes | 63.0 | 7 | 6 | 134318 / 0 / 1839 | 0.1417 | success |
| g02_asset_pipeline | 3 | Agora | PASS | yes | 105.5 | 13 | 14 | 50939 / 42496 / 4217 | 0.0721 | model finished |
| g02_asset_pipeline | 3 | Claude Code | PASS | yes | 94.0 | 9 | 8 | 189678 / 0 / 3205 | 0.2025 | success |
| k01_idempotent_charges | 1 | Agora | PASS | yes | 88.8 | 7 | 20 | 24019 / 27648 / 6473 | 0.0527 | verified (stopped after verification plateau) |
| k01_idempotent_charges | 1 | Claude Code | PASS | yes | 137.7 | 7 | 6 | 199741 / 0 / 11141 | 0.2443 | success |
| k01_idempotent_charges | 2 | Agora | PASS | yes | 74.7 | 7 | 7 | 36798 / 13312 / 5319 | 0.0594 | model finished |
| k01_idempotent_charges | 2 | Claude Code | PASS | yes | 58.6 | 5 | 4 | 115284 / 0 / 3420 | 0.1290 | success |
| k01_idempotent_charges | 3 | Agora | PASS | yes | 106.6 | 7 | 8 | 33213 / 17920 / 8492 | 0.0690 | model finished |
| k01_idempotent_charges | 3 | Claude Code | PASS | yes | 83.4 | 6 | 5 | 143324 / 0 / 4505 | 0.1613 | success |

## Aggregate over 9 runs (3 tasks)

| Arm | Runs | Oracle pass (95% Wilson CI) | Clean finish | Mean wall (s) | Tool calls | Input / Cache-read / Output tokens | Est. cost (CNY) | Cost per passing task (CNY) |
|---|---:|---|---:|---:|---:|---|---:|---:|
| Agora | 9 | 9/9 (100.0%, 95% CI 70.1%–100.0%) | 9/9 (100.0%) | 97.4 | 98 | 306405 / 242176 / 41021 | 0.4947 | 0.0550 |
| Claude Code | 9 | 9/9 (100.0%, 95% CI 70.1%–100.0%) | 9/9 (100.0%) | 197.7 | 81 | 2697093 / 0 / 92740 | 3.0681 | 0.3409 |

Paired outcomes Agora vs Claude Code over 9 same-seed pairs: both pass 9, only Agora 0, only Claude Code 0, neither 0.

Cost model: input 1 / cache-read 0.1 / output 4 CNY per 1M tokens (from result metadata).
