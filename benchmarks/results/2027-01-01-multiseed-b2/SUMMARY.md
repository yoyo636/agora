| Task | Seed | Arm | Oracle pass | Clean finish | Wall (s) | Turns/iters | Tool calls | Input / Cache-read / Output tokens | Est. cost (CNY) | Stop reason |
|---|---|---:|---|---|---:|---:|---:|---|---:|---|
| g01_player_controller | 1 | Agora | PASS | yes | 73.2 | 11 | 15 | 48431 / 29184 / 4668 | 0.0700 | model finished |
| g01_player_controller | 1 | Claude Code | PASS | yes | 31.5 | 4 | 3 | 88171 / 0 / 2177 | 0.0969 | success |
| g01_player_controller | 2 | Agora | PASS | yes | 57.8 | 9 | 10 | 25682 / 27648 / 4071 | 0.0447 | model finished |
| g01_player_controller | 2 | Claude Code | PASS | yes | 410.5 | 14 | 13 | 430439 / 0 / 28551 | 0.5446 | success |
| g01_player_controller | 3 | Agora | PASS | yes | 91.2 | 11 | 12 | 37782 / 39936 / 6443 | 0.0675 | model finished |
| g01_player_controller | 3 | Claude Code | PASS | yes | 102.6 | 9 | 8 | 175033 / 0 / 6775 | 0.2021 | success |
| k02_atomic_transfers | 1 | Agora | PASS | yes | 126.4 | 13 | 14 | 66071 / 43520 / 8757 | 0.1055 | verified (stopped after verification plateau) |
| k02_atomic_transfers | 1 | Claude Code | PASS | yes | 122.1 | 8 | 7 | 209510 / 0 / 8227 | 0.2424 | success |
| k02_atomic_transfers | 2 | Agora | PASS | yes | 136.8 | 13 | 15 | 52394 / 68608 / 10725 | 0.1022 | model finished |
| k02_atomic_transfers | 2 | Claude Code | PASS | yes | 67.1 | 6 | 5 | 140873 / 0 / 4176 | 0.1576 | success |
| k02_atomic_transfers | 3 | Agora | PASS | yes | 88.9 | 8 | 9 | 32364 / 39936 / 6712 | 0.0632 | verified (stopped after verification plateau) |
| k02_atomic_transfers | 3 | Claude Code | PASS | yes | 197.3 | 12 | 11 | 383288 / 0 / 14019 | 0.4394 | success |
| k04_cursor_pagination | 1 | Agora | PASS | yes | 99.1 | 13 | 15 | 52725 / 52224 / 7280 | 0.0871 | verified (stopped after verification plateau) |
| k04_cursor_pagination | 1 | Claude Code | PASS | yes | 126.9 | 10 | 9 | 273780 / 0 / 10028 | 0.3139 | success |
| k04_cursor_pagination | 2 | Agora | PASS | yes | 171.9 | 24 | 29 | 88007 / 142848 / 9838 | 0.1416 | verified (stopped after verification plateau) |
| k04_cursor_pagination | 2 | Claude Code | PASS | yes | 87.1 | 8 | 7 | 176078 / 0 / 5855 | 0.1995 | success |
| k04_cursor_pagination | 3 | Agora | PASS | yes | 103.8 | 12 | 16 | 52098 / 46080 / 7293 | 0.0859 | verified (stopped after verification plateau) |
| k04_cursor_pagination | 3 | Claude Code | PASS | yes | 82.2 | 6 | 5 | 145386 / 0 / 5822 | 0.1687 | success |

## Aggregate over 9 runs (3 tasks)

| Arm | Runs | Oracle pass (95% Wilson CI) | Clean finish | Mean wall (s) | Tool calls | Input / Cache-read / Output tokens | Est. cost (CNY) | Cost per passing task (CNY) |
|---|---:|---|---:|---:|---:|---|---:|---:|
| Agora | 9 | 9/9 (100.0%, 95% CI 70.1%–100.0%) | 9/9 (100.0%) | 105.5 | 135 | 455554 / 489984 / 65787 | 0.7677 | 0.0853 |
| Claude Code | 9 | 9/9 (100.0%, 95% CI 70.1%–100.0%) | 9/9 (100.0%) | 136.4 | 68 | 2022558 / 0 / 85630 | 2.3651 | 0.2628 |

Paired outcomes Agora vs Claude Code over 9 same-seed pairs: both pass 9, only Agora 0, only Claude Code 0, neither 0.

Cost model: input 1 / cache-read 0.1 / output 4 CNY per 1M tokens (from result metadata).
