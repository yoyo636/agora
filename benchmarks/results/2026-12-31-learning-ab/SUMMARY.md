# Cross-session learning transfer A/B (#8)

- Model: `sensenova-6.9-flash` at `https://token.sensenova.cn` (anthropic protocol, think_budget=8000, context=200000, max_out=16384, temperature=0.15)
- Mining tasks (subset A): `k01_idempotent_charges`, `b01_crate_export`, `g01_player_controller`
- Held-out tasks (subset B): `k03_authz_injection`, `b04_fence_array`, `g02_asset_pipeline`
- Seeds: 1,2,3; interleaved order from `order-seed=0`; prices CNY/1M tokens = 1,0.1,4

## Mined lessons from subset A

| Lesson | Title | Mined from |
|---|---|---|
| `repair_Bash` | Avoid known Bash failures |  |
| `repair_Edit` | Avoid known Edit failures |  |

## Held-out results (subset B)

| Arm | Oracle pass (95% Wilson CI) | Clean finish | Mean wall (s) | Mean iters | Mean tools | Mean in / cache / out tokens | Est. cost (CNY) | Cost per pass (CNY) |
|---|---:|---:|---:|---:|---:|---|---:|---:|
| Control (fresh home) | 9/9 (100.0%, 70.1%–100.0%) | 9/9 | 62.7 | 8.11 | 9.00 | 34,141 / 19,399 / 3,623 | 0.4551 | 0.0506 |
| Treatment (mined lessons) | 9/9 (100.0%, 70.1%–100.0%) | 9/9 | 72.2 | 9.44 | 10.44 | 38,507 / 30,948 / 4,296 | 0.5291 | 0.0588 |

Paired outcomes over 9 same-(task, seed) pairs: both pass 9, only treatment 0, only control 0, neither 0.

## Was any injected lesson actually heeded?

`runs_without_trigger` counts treatment runs where the failure signature a lesson warns about never appeared again (coarse proxy for heeded).

| Lesson | Injected runs | Runs still hit warned failure | Trigger hits | Runs without trigger |
|---|---:|---:|---:|---:|
| `repair_Bash` | 9 | 0 | 0 | 9 |
| `repair_Edit` | 9 | 1 | 2 | 8 |

## Honest notes

- n=3 seeds per arm is small; Wilson intervals are wide. Treat as directional.
- Lesson-following is approximated by absence of the warned failure signature in tool error messages; a model can ignore a lesson and still not hit that signature.
- Residual asymmetry: treatment prompts are longer by the injected lesson text; control has no extra text.

