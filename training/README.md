# Training arena

Specialist training ground for the three domain packs in `agora/core/domains.py`:
Blender scripted 3D modelling, Godot 4 3D games, and backend engineering.

Every task is a directory under `tasks/<domain>/<task>/`:

```
task.json    id, domain, difficulty, prompt, requires, timeout, oracle argv
seed/        starter files copied into a throwaway workspace for the agent
oracle.py    hidden verifier; runs against the workspace from outside, never inside
golden/      reference solution overlay, used only by `selftest`
```

An agent never sees `oracle.py` or `golden/`: only `seed/` is copied into its workspace.
Oracles start real processes (Blender in background mode, the real HTTP server + SQLite,
Godot headless) and assert measurable state, not prose.

## Commands

```bash
python3 training/harness.py list                      # all tasks, requirements, drafts
python3 training/harness.py selftest                  # seed must fail, golden must pass
python3 training/harness.py selftest --domain blender
python3 training/harness.py run --agent scripted --domain blender   # golden overlay, pipeline check
python3 training/harness.py run --agent agora --domain backend --model <model>
python3 training/harness.py run --agent claude --domain backend
python3 training/harness.py learn --domain backend --rounds 3 --model <model>   # compounding rounds on one home
python3 training/harness.py report training/results/<stamp>-<agent>.jsonl
```

Environment overrides: `AGORA_LLM_BASE_URL`, `AGORA_LLM_API_KEY` (Agora endpoint),
`AGORA_BLENDER_BIN`, `AGORA_GODOT_BIN` (binary discovery).

The Claude runner calls `claude -p <prompt> --permission-mode bypassPermissions`
in the task workspace; override with `--claude-bin`, `--permission-mode`, `--agent-arg`.
Results are written to `training/results/<timestamp>-<agent>.jsonl` plus a `.md` summary
(the directory is git-ignored).

## Current tasks

| domain | task | difficulty | what the oracle measures |
|---|---|---|---|
| blender | `b01_crate_export` | core | named 2 m cube, world bbox, manifold, Principled material, GLB round-trip |
| blender | `b02_manifold_cup` | core | watertight single-component lathe, tri budget, footprint, signed volume > 0, GLB |
| blender | `b03_material_render` | hard | scene composition, Cycles CPU settings, 480x360 PNG pixel statistics (blue coverage) |
| blender | `b04_fence_array` | core | collection membership, five post positions/sizes, shared material, GLB |
| blender | `b05_fix_script` | hard | repair starter script: applied transforms, baked geometry, material in GLB |
| blender | `b10_modifier_stack` | hard | live Mirror/Bevel/Subsurf stack, symmetric evaluated mesh, applied GLB, material |
| blender | `b11_rig_pose` | hard | two-bone armature, vertex-weight split, posed evaluation swings the top to |Y|=0.78, skinned GLB with bones and weights |
| blender | `b12_boolean_hole` | hard | live Boolean EXACT DIFFERENCE on an un-applied box, watertight evaluated result, volume 1.40 m3, centre ray misses the bore, applied GLB |
| blender | `b13_curve_pipe` | core | POLY bevel curve with capped ends converted to one watertight welded mesh, tube bounds/volume, GLB round-trip |
| blender | `b14_turntable` | hard | icosphere + floor + camera + light, linear 0->2*pi rotation action on rotation_euler[2], frame-13 yaw check, two 320x240 Cycles PNGs differ |
| blender | `b15_asset_kit` | hard | multi-step: four-object kit with fully applied transforms, three exact Principled materials, material-free ground, GLB round-trip contains only the three kit assets |
| blender | `b16_stack_with_bore` | hard | multi-step: exact three-slab stack (dims/centres), applied boolean through-bore radius 0.3 verified by vertical-ray crossing counts, three exact materials, GLB round-trip with bore and identity transforms |
| backend | `k01_idempotent_charges` | core | 400 validation, 200 replay, 409 conflict, 8 concurrent duplicates -> 1 row |
| backend | `k02_atomic_transfers` | hard | 400/404/409 paths, 16x6 concurrent storm, conserved total, exact balances |
| backend | `k03_authz_injection` | hard | Bearer auth, injection login 401, ownership on read/create/delete, DB intact |
| backend | `k04_cursor_pagination` | core | composite index, limit/cursor validation, full walk, inserts mid-walk |
| backend | `k09_conditional_etag` | hard | strong ETag, 304 If-None-Match, 428/412 If-Match, 12 concurrent PUTs -> 1 winner |
| backend | `k15_soft_delete_reuse` | core | partial unique index on active emails, soft-delete row kept, reuse, restore 409, create/restore races |
| backend | `k16_email_backfill` | core | idempotent migration script: email_norm backfill, duplicate_of flags, partial unique index, re-run no-op |
| backend | `k17_rate_limit` | hard | per-key 3/1000ms window, 429 + Retry-After, window reset, restart persistence, 8 concurrent -> 3x200 |
| backend | `k18_job_lease_queue` | hard | 16 workers x 30 jobs -> each claimed once, lease expiry reclaim, holder-checked ack/fail -> dead after 3, index |
| backend | `k19_path_traversal` | hard | raw HTTP probes: traversal/backslash/absolute -> 400, symlink escape -> 403, listing hides dots/dirs/links |
| backend | `k20_multi_api_project` | hard | multi-step: multi-file split (AST-checked), schema_migrations 1..2 + composite index, Bearer auth with hashed passwords, keyset pagination stable under mid-walk inserts, restart persistence |
| backend | `k21_signed_webhook_relay` | hard | multi-step: HMAC-SHA256 raw-body signatures + stale rejection, replay protection without re-contacting downstream, relay with retry loop (attempts/failed), persistence and retry-resume across restarts; oracle runs its own downstream (fail2/hang/ok modes) |
| backend | `k22_basic_webhook_relay` | medium | softened k21: HMAC-SHA256 raw-body signature enforcement, replay protection, relay with pending/delivered retry loop (no cap), persistence and retry-resume across one restart; oracle runs its own downstream (fail/ok modes) |
| game | `g01_player_controller` | core | input map, CharacterBody3D movement/jump simulated over physics frames |
| game | `g02_asset_pipeline` | core | Godot imports crate.glb, instanced mesh AABB, StaticBody3D box collider |
| game | `g03_dash_coyote` | hard | simulated input: coyote time, jump buffer, one dash per cooldown, dash distance, no double dash |
| game | `g05_pickup_score` | core | Area3D pickups, score label text after each touch, pickup freed once, no double count |
| game | `g06_pause_menu` | core | pause action toggles get_tree().paused, ALWAYS-mode HUD label flips, gameplay clock freezes then resumes |
| game | `g07_walk_cycle` | core | AnimationPlayer idle/walk clips from input, walk playhead advances, Visual bobs, jump does not override walk |
| game | `g09_save_load` | core | save to user:// path, reload restores position/score, corrupt file handled, no crash |
| game | `g10_enemy_patrol` | core | waypoint patrol at 2 m/s, 3 m horizontal detection flips state/label to Chase at 3.5 m/s, stops at 0.5 m, returns to Patrol |
| game | `g11_inventory` | core | three Area3D pickups stack gold 5+5 and apple 1 in the HUD label, pickups free themselves and never double-count, add_item/use_item/count_of guards |
| game | `g12_checkpoint_respawn` | hard | checkpoints update respawn point, KillZone takes lives 3->2->1->0, respawns at start/(2,1,0)/(5,1,0), Game Over stops processing and ignores later falls |
| game | `g13_game_loop` | hard | multi-step: coins score once, hazards cost one life and respawn the player, game over freezes the loop and ignores coins/hazards (they must not self-consume), restart resets and re-enables collection |

All 36 tasks are verified by `selftest`. The Godot tasks were validated on Godot
4.8-stable (macOS arm64); `g02` runs an import pass first, because Godot only generates
its `.godot/imported` cache on import and an instanced GLB cannot load without it.

When the agent runs a task it gets the arena's hidden checks only indirectly: the
workspace contains `seed/`, while measurement happens through the domain tools
(`BlenderInspect`, `BlenderRender`, `GodotCheck`, `HttpRequest`, `SqliteQuery`) or its
own commands. `learn` runs several rounds against one persistent agent home and prints
the pass rate per round plus the procedure skills carried between rounds.

## Adding a task

1. Create `tasks/<domain>/<task_id>/task.json` with `id`, `domain`, `title`, `difficulty`,
   `requires`, `prompt`, and (for Blender) the `oracle` argv:
   `["{blender}", "--background", "--factory-startup", "--python", "{taskdir}/oracle.py", "--", "{workdir}"]`.
   The default oracle argv is `["{python}", "{taskdir}/oracle.py", "{workdir}"]`.
2. Put starter files in `seed/` (if the task starts from an existing project) and the
   reference solution in `golden/`.
3. Write `oracle.py` so it prints one final line
   `ORACLE_RESULT {"ok": true|false, "checks": {...}, "errors": [...]}` and exits 0/1.
   Assert numbers and state (dimensions, topology, HTTP status, SQLite rows, pixels).
4. Run `selftest` — the starter state must fail and the golden solution must pass.
   If the golden fails, fix the oracle or the golden; never soften the task spec.

The full design, curriculum, fair-comparison protocol against Claude Code, and roadmap are in
[`docs/SPECIALIST_TRAINING.md`](../docs/SPECIALIST_TRAINING.md).
