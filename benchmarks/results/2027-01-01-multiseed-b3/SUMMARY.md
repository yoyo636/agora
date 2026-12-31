| Task | Seed | Arm | Oracle pass | Clean finish | Wall (s) | Turns/iters | Tool calls | Input / Cache-read / Output tokens | Est. cost (CNY) | Stop reason |
|---|---|---:|---|---|---:|---:|---:|---|---:|---|
| g12_checkpoint_respawn | 1 | Agora | PASS | yes | 177.2 | 12 | 15 | 68324 / 52736 / 14218 | 0.1305 | model finished |
| g12_checkpoint_respawn | 1 | Claude Code | PASS | yes | 354.0 | 13 | 12 | 334441 / 0 / 25824 | 0.4377 | success |
| g12_checkpoint_respawn | 2 | Agora | PASS | yes | 186.8 | 15 | 19 | 66790 / 97792 / 14238 | 0.1335 | model finished |
| g12_checkpoint_respawn | 2 | Claude Code | PASS | no | 900.0 | None | 30 | n/a | n/a | timed_out |
| g12_checkpoint_respawn | 3 | Agora | PASS | yes | 161.1 | 12 | 15 | 49426 / 65536 / 15170 | 0.1167 | model finished |
| g12_checkpoint_respawn | 3 | Claude Code | PASS | yes | 574.9 | 22 | 21 | 925010 / 0 / 39882 | 1.0845 | success |
| k09_conditional_etag | 1 | Agora | PASS | yes | 128.0 | 14 | 16 | 72071 / 66560 / 9684 | 0.1175 | model finished |
| k09_conditional_etag | 1 | Claude Code | PASS | yes | 157.2 | 8 | 7 | 211089 / 0 / 12886 | 0.2626 | success |
| k09_conditional_etag | 2 | Agora | PASS | yes | 162.1 | 10 | 9 | 55431 / 29184 / 13829 | 0.1137 | model finished |
| k09_conditional_etag | 2 | Claude Code | PASS | yes | 119.5 | 9 | 8 | 231038 / 0 / 9284 | 0.2682 | success |
| k09_conditional_etag | 3 | Agora | PASS | yes | 100.5 | 9 | 8 | 51885 / 23040 / 8755 | 0.0892 | model finished |
| k09_conditional_etag | 3 | Claude Code | PASS | yes | 91.4 | 7 | 6 | 174957 / 0 / 6006 | 0.1990 | success |
| k15_soft_delete_reuse | 1 | Agora | PASS | yes | 92.0 | 7 | 14 | 32467 / 24064 / 8048 | 0.0671 | verified (stopped after verification plateau) |
| k15_soft_delete_reuse | 1 | Claude Code | PASS | yes | 113.9 | 7 | 6 | 181620 / 0 / 8487 | 0.2156 | success |
| k15_soft_delete_reuse | 2 | Agora | PASS | yes | 94.5 | 8 | 9 | 29963 / 37888 / 7824 | 0.0650 | model finished |
| k15_soft_delete_reuse | 2 | Claude Code | PASS | yes | 205.3 | 14 | 13 | 450158 / 0 / 15239 | 0.5111 | success |

## Aggregate over 8 runs (3 tasks)

| Arm | Runs | Oracle pass (95% Wilson CI) | Clean finish | Mean wall (s) | Tool calls | Input / Cache-read / Output tokens | Est. cost (CNY) | Cost per passing task (CNY) |
|---|---:|---|---:|---:|---:|---|---:|---:|
| Agora | 8 | 8/8 (100.0%, 95% CI 67.6%–100.0%) | 8/8 (100.0%) | 137.8 | 105 | 426357 / 396800 / 91766 | 0.8331 | 0.1041 |
| Claude Code | 8 | 8/8 (100.0%, 95% CI 67.6%–100.0%) | 7/8 (87.5%) | 314.5 | 103 | 2508313 / 0 / 117608 | 2.9787 | 0.3723 |

Paired outcomes Agora vs Claude Code over 8 same-seed pairs: both pass 8, only Agora 0, only Claude Code 0, neither 0.

Cost model: input 1 / cache-read 0.1 / output 4 CNY per 1M tokens (from result metadata).
