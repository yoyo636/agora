| Task | Seed | Arm | Oracle pass | Clean finish | Wall (s) | Turns/iters | Tool calls | Input / Cache-read / Output tokens | Est. cost (CNY) | Stop reason |
|---|---|---:|---|---|---:|---:|---:|---|---:|---|
| b02_manifold_cup | 1 | Agora | PASS | yes | 65.6 | 9 | 10 | 31588 / 24064 / 3701 | 0.0488 | model finished |
| b02_manifold_cup | 1 | Claude Code | PASS | no | 600.0 | None | 17 | n/a | n/a | timed_out |
| b02_manifold_cup | 1 | Kimi Code | FAIL | yes | 267.9 | 10 | 9 | 106840 / 170496 / 17362 | 0.1933 | completed |
| b03_material_render | 1 | Agora | PASS | yes | 210.0 | 5 | 6 | 14856 / 12288 / 2973 | 0.0280 | verified (stopped after verification plateau) |
| b03_material_render | 1 | Claude Code | PASS | yes | 346.3 | 25 | 24 | 667351 / 0 / 20748 | 0.7503 | success |
| b03_material_render | 1 | Kimi Code | PASS | yes | 236.3 | 15 | 14 | 150003 / 257536 / 15458 | 0.2376 | completed |
| g01_player_controller | 1 | Agora | PASS | yes | 61.2 | 8 | 9 | 31001 / 17408 / 4479 | 0.0507 | verified (stopped after verification plateau) |
| g01_player_controller | 1 | Claude Code | PASS | yes | 92.7 | 10 | 9 | 169671 / 0 / 5850 | 0.1931 | success |
| g01_player_controller | 1 | Kimi Code | PASS | yes | 106.2 | 9 | 11 | 79825 / 86528 / 7358 | 0.1179 | completed |
| g02_asset_pipeline | 1 | Agora | PASS | yes | 44.6 | 7 | 8 | 24832 / 15360 / 2339 | 0.0357 | model finished |
| g02_asset_pipeline | 1 | Claude Code | PASS | yes | 66.6 | 7 | 6 | 160192 / 0 / 1963 | 0.1680 | success |
| g02_asset_pipeline | 1 | Kimi Code | PASS | yes | 115.6 | 10 | 13 | 82919 / 103424 / 5978 | 0.1172 | completed |
| k01_idempotent_charges | 1 | Agora | PASS | yes | 205.8 | 11 | 13 | 49703 / 34816 / 5555 | 0.0754 | verified (stopped after verification plateau) |
| k01_idempotent_charges | 1 | Claude Code | PASS | yes | 65.2 | 6 | 5 | 140712 / 0 / 4335 | 0.1581 | success |
| k01_idempotent_charges | 1 | Kimi Code | PASS | yes | 57.5 | 5 | 4 | 54424 / 29184 / 4420 | 0.0750 | completed |
| k02_atomic_transfers | 1 | Agora | PASS | yes | 109.0 | 6 | 6 | 33550 / 15360 / 8334 | 0.0684 | model finished |
| k02_atomic_transfers | 1 | Claude Code | FAIL | yes | 114.9 | 8 | 7 | 200942 / 0 / 7464 | 0.2308 | success |
| k02_atomic_transfers | 1 | Kimi Code | PASS | yes | 57.5 | 6 | 5 | 39433 / 58368 / 3568 | 0.0595 | completed |

## Aggregate over 6 runs (6 tasks)

| Arm | Runs | Oracle pass (95% Wilson CI) | Clean finish | Mean wall (s) | Tool calls | Input / Cache-read / Output tokens | Est. cost (CNY) | Cost per passing task (CNY) |
|---|---:|---|---:|---:|---:|---|---:|---:|
| Agora | 6 | 6/6 (100.0%, 95% CI 61.0%–100.0%) | 6/6 (100.0%) | 116.0 | 52 | 185530 / 119296 / 27381 | 0.3070 | 0.0512 |
| Claude Code | 6 | 5/6 (83.3%, 95% CI 43.6%–97.0%) | 5/6 (83.3%) | 214.3 | 68 | 1338868 / 0 / 40360 | 1.5003 | 0.3001 |
| Kimi Code | 6 | 5/6 (83.3%, 95% CI 43.6%–97.0%) | 6/6 (100.0%) | 140.2 | 56 | 513444 / 705536 / 54144 | 0.8006 | 0.1601 |

Paired outcomes Agora vs Claude Code over 6 same-seed pairs: both pass 5, only Agora 1, only Claude Code 0, neither 0.

Paired outcomes Agora vs Kimi Code over 6 same-seed pairs: both pass 5, only Agora 1, only Kimi Code 0, neither 0.

Paired outcomes Claude Code vs Kimi Code over 6 same-seed pairs: both pass 4, only Claude Code 1, only Kimi Code 1, neither 0.

Cost model: input 1 / cache-read 0.1 / output 4 CNY per 1M tokens (from result metadata).
