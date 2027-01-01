| Task | Seed | Arm | Oracle pass | Clean finish | Wall (s) | Turns/iters | Tool calls | Input / Cache-read / Output tokens | Est. cost (CNY) | Stop reason |
|---|---|---:|---|---|---:|---:|---:|---|---:|---|
| b15_asset_kit | 1 | Agora | PASS | yes | 56.1 | 8 | 8 | 39008 / 13824 / 4611 | 0.0588 | model finished |
| b15_asset_kit | 1 | Claude Code | PASS | yes | 120.6 | 13 | 12 | 354298 / 0 / 7308 | 0.3835 | success |
| b15_asset_kit | 2 | Agora | PASS | yes | 42.4 | 5 | 6 | 27093 / 3584 / 3195 | 0.0402 | model finished |
| b15_asset_kit | 2 | Claude Code | PASS | yes | 97.5 | 7 | 6 | 175437 / 0 / 6059 | 0.1997 | success |
| b15_asset_kit | 3 | Agora | PASS | yes | 66.5 | 7 | 7 | 36832 / 12800 / 5661 | 0.0608 | model finished |
| b15_asset_kit | 3 | Claude Code | PASS | yes | 49.3 | 6 | 5 | 138717 / 0 / 3480 | 0.1526 | success |
| k20_multi_api_project | 1 | Agora | PASS | yes | 100.4 | 7 | 9 | 41687 / 18432 / 9615 | 0.0820 | model finished |
| k20_multi_api_project | 1 | Claude Code | PASS | yes | 227.1 | 17 | 16 | 528997 / 0 / 23098 | 0.6214 | success |
| k20_multi_api_project | 2 | Agora | PASS | yes | 86.6 | 8 | 8 | 48377 / 21504 / 8239 | 0.0835 | model finished |
| k20_multi_api_project | 2 | Claude Code | PASS | yes | 150.0 | 12 | 11 | 330898 / 0 / 16708 | 0.3977 | success |
| k20_multi_api_project | 3 | Agora | PASS | yes | 97.6 | 8 | 10 | 48177 / 23552 / 9547 | 0.0887 | verified (stopped after verification plateau) |
| k20_multi_api_project | 3 | Claude Code | PASS | yes | 174.7 | 13 | 12 | 423555 / 0 / 18760 | 0.4986 | success |

## Aggregate over 6 runs (2 tasks)

| Arm | Runs | Oracle pass (95% Wilson CI) | Clean finish | Mean wall (s) | Tool calls | Input / Cache-read / Output tokens | Est. cost (CNY) | Cost per passing task (CNY) |
|---|---:|---|---:|---:|---:|---|---:|---:|
| Agora | 6 | 6/6 (100.0%, 95% CI 61.0%–100.0%) | 6/6 (100.0%) | 74.9 | 48 | 241174 / 93696 / 40868 | 0.4140 | 0.0690 |
| Claude Code | 6 | 6/6 (100.0%, 95% CI 61.0%–100.0%) | 6/6 (100.0%) | 136.5 | 62 | 1951902 / 0 / 75413 | 2.2536 | 0.3756 |

Paired outcomes Agora vs Claude Code over 6 same-seed pairs: both pass 6, only Agora 0, only Claude Code 0, neither 0.

Cost model: input 1 / cache-read 0.1 / output 4 CNY per 1M tokens (from result metadata).
