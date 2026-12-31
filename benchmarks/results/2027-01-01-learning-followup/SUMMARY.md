# Cross-session learning transfer A/B (#8)

- Model: `sensenova-6.9-flash` at `https://token.sensenova.cn` (anthropic protocol, think_budget=8000, context=200000, max_out=16384, temperature=0.15)
- Mining tasks (subset A): `k01_idempotent_charges`, `b01_crate_export`, `g01_player_controller`
- Held-out tasks (subset B): `k18_job_lease_queue`, `b14_turntable`, `g12_checkpoint_respawn`
- Seeds: 1,2,3; interleaved order from `order-seed=0`; prices CNY/1M tokens = 1,0.1,4

## Mined lessons from subset A

| Lesson | Title | Task class | Mined from |
|---|---|---|---|
| `repair_Bash` | Avoid known Bash failures | — |  |
| `repair_Edit` | Avoid known Edit failures | — |  |
| `taskclass_backend_http_service` | Working procedure for backend/http-service | `backend/http-service` |  |
| `taskclass_blender_build_script` | Working procedure for blender/build-script | `blender/build-script` |  |
| `taskclass_game_godot_project` | Working procedure for game/godot-project | `game/godot-project` |  |

**Task-class procedures:** 3 of 5 mined lessons are class-scoped and injected only into sessions of the same class; the rest are generic discipline lessons.

## Held-out results (subset B)

| Arm | Oracle pass (95% Wilson CI) | Clean finish | Mean wall (s) | Mean iters | Mean tools | Mean in / cache / out tokens | Est. cost (CNY) | Cost per pass (CNY) |
|---|---:|---:|---:|---:|---:|---|---:|---:|
| Control (fresh home) | 9/9 (100.0%, 70.1%–100.0%) | 9/9 | 112.5 | 11.56 | 13.22 | 63,158 / 45,056 / 10,914 | 1.0019 | 0.1113 |
| Treatment (mined lessons) | 9/9 (100.0%, 70.1%–100.0%) | 9/9 | 112.9 | 10.44 | 12.00 | 51,526 / 42,325 / 10,798 | 0.8906 | 0.0990 |

Paired outcomes over 9 same-(task, seed) pairs: both pass 9, only treatment 0, only control 0, neither 0.

## Was any injected lesson actually heeded?

`runs_without_trigger` counts treatment runs where the failure signature a lesson warns about never appeared again (coarse proxy for heeded).

| Lesson | Injected runs | Runs still hit warned failure | Trigger hits | Runs without trigger |
|---|---:|---:|---:|---:|
| `repair_Bash` | 9 | 0 | 0 | 9 |
| `repair_Edit` | 9 | 2 | 2 | 7 |
| `taskclass_backend_http_service` | 9 | 0 | 0 | 9 |
| `taskclass_blender_build_script` | 9 | 0 | 0 | 9 |
| `taskclass_game_godot_project` | 9 | 0 | 0 | 9 |

## Honest notes

- n=3 seeds per arm is small; Wilson intervals are wide. Treat as directional.
- Lesson-following is approximated by absence of the warned failure signature in tool error messages; a model can ignore a lesson and still not hit that signature.
- Residual asymmetry: treatment prompts are longer by the injected lesson text; control has no extra text.

