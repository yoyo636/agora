# Agora vs Claude Code: same-model paired benchmarks (honest report)

> **中文速览**：在完全相同模型（`sensenova-6.9-flash`）、thinking budget（`8000`）、上下文窗口（`200,000`）与最大输出（`16,384`）下，用同一隐藏 oracle 对比 Agora 与 Claude Code `2.1.178`。分档优化前 Agora 后端容易陷入过度验证（`k02` 撞满 60 轮、`k01` 跑了 46 轮）；加入三档画像、精简挂载扩充工具、验证平台期早停后，`k01`/`k02` 收敛明显改善，3D/游戏四题总墙钟约 254.8s（Claude Code 为 1274.1s）。但原版 `b03` 因暴露出的两个真实 bug（`ToolLoad` 未进调度表 + Blender playbook 第 4 条误导 apply location）未过隐藏 oracle。两处 bug 已修复，单题复测 `b03` 通过（88.4s、9 轮）。所有配对数据均为 **n=1**，不构成统计显著的胜率结论。原始脱敏 JSON 在 `benchmarks/results/`。

### Multi-seed protocol (n >= 3)

`benchmarks/ab_compare.py --seeds 1,2,3` reruns every paired task in isolated workspaces, homes and Claude
config dirs with deterministically shuffled job order (`--order-seed`) and records prices + residual
asymmetries in `run_metadata.json`. `benchmarks/summarize_results.py` reports, per arm, oracle pass rate with
a 95% Wilson score interval, clean-finish rate, mean wall time, tool calls, token totals, estimated total cost
and cost per passing task, plus paired outcomes (both pass / only Agora / only Claude Code / neither). Results
are meant to be stored under `benchmarks/results/YYYY-MM-DD-multiseed/` and regenerated with one command.
Numbers for that run are published in this file once collected; until then every table below is **n=1 per task**
and must be read as directional evidence only.

## 1. Protocol and what was controlled

- **Model**: `sensenova-6.9-flash` for both arms (same weights, same upstream gateway `https://token.sensenova.cn`).
- **Thinking budget**: `thinking.budget_tokens = 8000` for both. Claude Code `2.1.178` natively emits `thinking.type = "adaptive"` and extra request fields, so its traffic goes through `benchmarks/anthropic_compat_shim.py` on `127.0.0.1:18999`, which rewrites `adaptive` to `enabled` with `budget_tokens = 8000` (passed via `x-think-budget: 8000` header) and strips fields the third-party endpoint rejects. Agora connects directly to the upstream using its native Anthropic Messages client (`--protocol anthropic --think-budget 8000`).
- **Context window and output**: context window `200,000` tokens (`CLAUDE_CODE_AUTO_COMPACT_WINDOW` for Claude; `--context-tokens` for Agora), requested max output tokens `16,384` (`CLAUDE_CODE_MAX_OUTPUT_TOKENS` and `--max-tokens`).
- **Task conditions**: identical prompt, identical seed workspace copy, hidden oracle run *outside* the agent workspace by `training/harness.py`, fresh `AGORA_HOME` per run (no lessons carried over), `--no-snapshot` to avoid checkpoint overhead.
- **Concurrency**: Agora and Claude Code for the same task start simultaneously on separate workspaces; two task pairs run in parallel lanes (lane 1: `k02 → b03 → g01`; lane 2: `k01 → b02 → g02`).

### Residual asymmetries (known and not hidden)
1. **Temperature**: Claude Code does not expose a portable temperature flag and ran at upstream default. Agora ran with profile defaults — baseline `0.2`, after-optimization `medium` profile `0.15` (`--model-tier` left at CLI default `auto`, classifying `sensenova-6.9-flash` as `medium`).
2. **Endpoint prompt caching**: `cache_read_input_tokens` reported for Claude Code through the shim was **0** on all runs, so nearly all of Claude Code's repeated context was billed as uncached input on this gateway. On Anthropic's first-party API (or with working cache breakpoints), Claude Code's bill would benefit from prompt-cache discounts. Do not extrapolate these token bills to Anthropic's official billing.
3. **System prompt and tool schemas**: smaller in Agora by design (that is part of what is being evaluated).
4. **Baseline parser artifact**: baseline result files were collected by an early script that stored only the first word of Agora's stop reason (`"model"` = `model finished`, `"iteration"` = iteration limit reached) and did not capture Agora's token usage on 5 of 6 tasks (`g02` was captured). The after-run recorded full per-turn usage for all 6 tasks.

## 2. Baseline (before model-tier profiles and plateau stop)

Raw JSON: [`benchmarks/results/2026-12-30-baseline/`](../benchmarks/results/2026-12-30-baseline/) (filenames `<task_id>.json`).

```text
| Task | Arm | Oracle pass | Clean finish | Wall (s) | Turns/iters | Tool calls | Input / Cache-read / Output tokens | Stop reason |
|---|---|---|---|---|---:|---:|---|---|
| b02_manifold_cup | Agora | PASS | yes | 310.7 | 38 | 39 | n/a | model |
|  | Claude Code | PASS | no | 600.0 | None | 29 | n/a | timed_out |
| b03_material_render | Agora | PASS | yes | 177.6 | 19 | 21 | n/a | model |
|  | Claude Code | PASS | yes | 647.7 | 34 | 33 | 1257210 / 0 / 25533 (¥1.3593) | success |
| g01_player_controller | Agora | PASS | yes | 78.4 | 11 | 12 | n/a | model |
|  | Claude Code | PASS | yes | 73.0 | 8 | 7 | 143064 / 0 / 4496 (¥0.1610) | success |
| g02_asset_pipeline | Agora | PASS | yes | 101.2 | 14 | 13 | 58154 / 34816 / 5296 (¥0.0828) | model |
|  | Claude Code | PASS | yes | 106.3 | 11 | 10 | 275515 / 0 / 4572 (¥0.2938) | success |
| k01_idempotent_charges | Agora | PASS | yes | 229.9 | 46 | 52 | n/a | model |
|  | Claude Code | PASS | yes | 102.0 | 8 | 7 | 204465 / 0 / 7044 (¥0.2326) | success |
| k02_atomic_transfers | Agora | PASS | no | 423.3 | 60 | 99 | n/a | iteration |
|  | Claude Code | PASS | yes | 86.9 | 5 | 4 | 117690 / 0 / 5199 (¥0.1385) | success |

Summary over 6 paired tasks:
- **Agora**: oracle pass 6/6, clean finish 5/6, total wall 1321.1s, tool calls 236, tokens 58154 input + 34816 cache-read + 5296 output tokens, ¥0.0828 at specified prices (1 tasks with usage)
- **Claude Code**: oracle pass 6/6, clean finish 5/6, total wall 1615.9s, tool calls 90, tokens 1997944 input + 0 cache-read + 46844 output tokens, ¥2.1853 at specified prices (5 tasks with usage)
```

Key baseline findings:
- Both arms solved **6/6** on the hidden oracle, but **clean finish** was **5/6** for both: Agora `k02` hit the 60-iteration cap (`99` tool calls, `423.3s`) even though the code on disk passed the oracle; Claude Code `b02` hit the 600s wall-clock timeout (`600.0s`, `29` tool calls) with passing artefacts on disk.
- Agora's backend iterations were dominated by repeated verification (`HttpRequest`, `Bash`, `SqliteQuery` loops) instead of stopping once verified.

## 3. After model-tier profiles, extra tools and plateau early-stop (pre-hotfix paired run)

Changes in this arm:
- `agora/core/modeltuning.py` — `strong`/`medium`/`weak` profiles, `--model-tier auto` (`sensenova-6.9-flash` → `medium`, temp `0.15`, `max_nudges=4`, `plateau_grace=2`, max tool output `8,000` chars) and stop-contract overlay.
- 9 extra tools (`MultiEdit`, `TestRun`, `SyntaxCheck`, `HttpBatch`, `GitDiff`, `WebFetch`, `JsonQuery`, `FindSymbol`, `ImageStats`) via tier-filtered active set + deferred `ToolLoad` mechanism; backend domain had 17 active tools (~2,703 schema tokens) and Blender 14 active tools.
- `_verification_gap` accepts domain verification tools (`BlenderRun`, `BlenderInspect`, `BlenderRender`, `GodotRun`, `GodotCheck`) and `TestRun` in addition to `Bash` (and tracks `MultiEdit` as a change), stops early on a verification plateau, and records verified-at-cap sessions as `ok=True` without writing a spurious `task.failed` lesson event.

Raw JSON (unmodified pre-hotfix run record): [`benchmarks/results/2026-12-30-tier-profile/`](../benchmarks/results/2026-12-30-tier-profile/).

| Task | Arm | Oracle pass | Clean finish | Wall (s) | Turns/iters | Tool calls | Input / Cache-read / Output tokens | Stop reason |
|---|---|---|---|---|---:|---:|---|---|
| b02_manifold_cup | Agora | PASS | yes | 51.8 | 5 | 6 | 16343 / 9216 / 2918 (¥0.0289) | model finished |
|  | Claude Code | PASS | yes | 486.2 | 21 | 20 | 714468 / 0 / 18273 (¥0.7876) | success |
| b03_material_render | Agora | FAIL | yes | 73.9 | 8 | 8 | 30870 / 17408 / 4587 (¥0.0510) | model finished |
|  | Claude Code | PASS | yes | 470.8 | 21 | 20 | 644017 / 0 / 19366 (¥0.7215) | success |
| g01_player_controller | Agora | PASS | yes | 67.1 | 8 | 10 | 27849 / 18944 / 4120 (¥0.0462) | model finished |
|  | Claude Code | PASS | yes | 86.3 | 8 | 7 | 192558 / 0 / 5344 (¥0.2139) | success |
| g02_asset_pipeline | Agora | PASS | yes | 62.0 | 11 | 11 | 46109 / 19456 / 2537 (¥0.0582) | model finished |
|  | Claude Code | PASS | yes | 230.8 | 13 | 12 | 247915 / 0 / 4109 (¥0.2644) | success |
| k01_idempotent_charges | Agora | PASS | yes | 321.2 | 19 | 33 | 83429 / 126976 / 12932 (¥0.1479) | verified (stopped after verification plateau) |
|  | Claude Code | PASS | yes | 111.4 | 6 | 5 | 154633 / 0 / 9187 (¥0.1914) | success |
| k02_atomic_transfers | Agora | PASS | yes | 172.7 | 12 | 11 | 76101 / 45568 / 15352 (¥0.1421) | model finished |
|  | Claude Code | PASS | yes | 230.9 | 13 | 12 | 415728 / 0 / 14765 (¥0.4748) | success |

Summary over 6 paired tasks:
- **Agora**: oracle pass 5/6, clean finish 6/6, total wall 748.7s, tool calls 79, tokens 280701 input + 237568 cache-read + 42446 output tokens, ¥0.4742 at specified prices (6 tasks with usage)
- **Claude Code**: oracle pass 6/6, clean finish 6/6, total wall 1616.4s, tool calls 76, tokens 2369319 input + 0 cache-read + 71044 output tokens, ¥2.6535 at specified prices (6 tasks with usage)

### Side-by-side (baseline Agora vs after Agora vs after Claude Code)

| Task | Oracle: Agora after (baseline Agora) | Oracle: Claude after | Clean finish: Agora after (iters) | Clean finish: Claude after (turns) | Wall s: base Agora → after Agora (Claude after) | Tool calls: base → after (Claude after) | Agora after stop reason |
|---|---|---|---|---|---|---|---|
| k01 | PASS (base PASS) | PASS | yes (19 it) | yes (6 turns) | 229.9s → 321.2s (CC 111.4s) | 52 → 33 (CC 5) | verified (stopped after verification plateau) |
| k02 | PASS (base PASS) | PASS | yes (12 it) | yes (13 turns) | 423.3s → 172.7s (CC 230.9s) | 99 → 11 (CC 12) | model finished |
| b02 | PASS (base PASS) | PASS | yes (5 it) | yes (21 turns) | 310.7s → 51.8s (CC 486.2s) | 39 → 6 (CC 20) | model finished |
| b03 | FAIL (base PASS) | PASS | yes (8 it) | yes (21 turns) | 177.6s → 73.9s (CC 470.8s) | 21 → 8 (CC 20) | model finished |
| g01 | PASS (base PASS) | PASS | yes (8 it) | yes (8 turns) | 78.4s → 67.1s (CC 86.3s) | 12 → 10 (CC 7) | model finished |
| g02 | PASS (base PASS) | PASS | yes (11 it) | yes (13 turns) | 101.2s → 62.0s (CC 230.8s) | 13 → 11 (CC 12) | model finished |

### Token usage and cost on this endpoint (after paired arm, all 6 tasks)
- **Agora (6 tasks, sum of per-turn usage)**: 280,701 uncached input + 237,568 cache-read + 42,446 output tokens. At SenseNova's published CNY list prices for 6.9 Flash (¥1/M input, ¥0.1/M cache-read, ¥4/M output; reported `input_tokens` treated as uncached and cache-read added on top) = **¥0.4742**.
- **Claude Code (6 tasks, from `result.usage`)**: 2,369,319 input + 0 cache-read + 71,044 output tokens = **¥2.6535** at the same prices.
- Caveat: Claude Code's `usage` in its `result` event sums input tokens across turns differently from some per-turn logs, and cache-read was 0 here; treat the ¥ figures as an order-of-magnitude comparison for *this specific third-party gateway*, not a universal price ratio. Sum of individual task runtimes (lanes ran concurrently, so end-to-end elapsed wall clock was ~17.6 minutes): Agora baseline **1321.1s**, Agora after **748.7s**, Claude Code after **1616.4s**.

## 4. Regressions found and fixed after the paired run (no cherry-picking)

### What went wrong in the paired run

1. **Backend efficiency improved a lot.** `k02` went from 60 iterations / 99 tool calls / 423.3s (no clean finish) to **12 iterations / 11 tool calls / 172.7s**, `ok_flag=True` and oracle PASS. `k01` went from 46 to **19 iterations**, exiting cleanly via verification-plateau early stop with oracle PASS (wall 321.2s vs baseline 229.9s — partly because `HttpBatch` and load checks still ran during the plateau grace window; Claude Code solved `k01` faster in both runs: 102.0s / 111.4s with only 5–7 tool calls).
2. **Blender `b03` regressed on the hidden oracle (`oracle.ok=False`, `kernel ok_flag=True`).** Agora finished in 8 iterations / 73.9s, placing the orb's object origin at `[0, 0, 0]` instead of `[0, 0, 0.5]` (half-sunk into the floor). Two harness bugs contributed:
   - **Bug A — `ToolLoad` missing from `Kernel.by_name`.** `ToolLoad` was appended to `self.tools` (its schema was sent to the model) but `self.by_name` was built from `catalog` only. When the model called `ToolLoad(names=["ImageStats"])`, it received `Error: unknown tool 'ToolLoad'`. Our earlier unit test missed this because its second scripted call invoked a deferred tool *directly*, which succeeded via the separate auto-load fallback (`if call.name in self._deferred`) without asserting `ToolLoad`'s own output was not an error.
   - **Bug B — Blender playbook rule 4 contradicted object-origin checks.** Rule 4 said `bake transforms ... location applied unless the brief asks for a live transform`. Applying location in Blender bakes position offsets into mesh vertices and resets `obj.location` to `(0,0,0)`. Pre-optimization Agora ignored that part of the rule and set `obj.location` directly, passing `b03`; post-optimization Agora (temp 0.15, stronger instruction adherence) followed rule 4 literally via `bmesh.ops.translate`, so `BlenderInspect` showed `loc=[0.0, 0.0, 0.0]` and the model considered it consistent with its "bake location" instruction.

### Fixes applied after the paired run (current `main`)

- `kernel.py`: `self.by_name` now also registers `self._tool_load_tool` so `ToolLoad` executes normally. Unit test strengthened to assert `"ToolLoad" in k.by_name` and `"Enabled tools: JsonQuery" in k.steps[0].output` (not just overall `res.ok`).
- `domains.py`: Blender playbook rule 4 rewritten to apply **scale only** and keep `obj.location` at the exact world position given in the brief (explicitly warning never to apply location because inspectors check `obj.location`).
- `cli.py`: `KernelConfig.model_tier` now receives the user's `tier_arg` (`"auto"` by default) plus `probe_score` instead of the already-resolved tier string, so `kernel.profile.source` reports `"rules"` (not `"override"`) and live probe downgrade scores are honored.
- `kernel.py` / `modeltuning.py`: domain evidence gate for the backend pack (`DOMAIN_EVIDENCE_TOOLS`). After the last edit, `HttpRequest` / `HttpBatch` / `SqliteQuery` / `TestRun` must succeed for `--domain backend`; a plain `Bash` exit 0 (for example `python -m py_compile`) no longer satisfies the backend verification contract. Found while writing the backend recipe on 2026-12-31: the first live run was reported `verified` after only a syntax check; with the gate, the next run ran `HttpBatch` (11 requests) and two `SqliteQuery` read-backs after its edit before the plateau stop (`docs/recipes/backend-hardening.md` §4). The paired numbers in sections 2–5 were recorded before this gate. Generalized on 2026-12-31 to the other two packs: `--domain blender` requires `BlenderRun` / `BlenderInspect` / `BlenderRender` after the last edit and `--domain game` requires `GodotRun` / `GodotCheck`; domains without an entry keep the generic Bash/TestRun rule.

### Post-hotfix verification probe (Agora-only, NOT an A/B pair)

Re-ran `b03_material_render` with Agora after those three fixes (same model, budget 8000, ctx 200k, max_out 16384, `model_tier=auto`; saved in `benchmarks/results/2026-12-30-toolload-hotfix/`):

- **Result**: `oracle.ok = True` (`orb_center = [0.0, 0.0, 0.5]`), `ok_flag = True`, `reason = "verified (stopped after verification plateau)"`.
- **Efficiency**: **88.4s**, **9 iterations**, **11 tool calls** (`Bash:2, BlenderInspect:1, BlenderRun:1, Edit:2, Glob:1, ImageStats:1, Read:1, ToolLoad:1, Write:1`).
- **ToolLoad verified working**: model called `ToolLoad` once successfully and then actually invoked `ImageStats` once (in the pre-hotfix run it errored and `ImageStats` was never called). Tier line reported `tier=medium (source=rules) active_tools=14 deferred_tools=14 temp=0.15 max_iter=60`.
- **Tokens / cost**: `40,439` input + `13,312` cache-read + `4,269` output tokens (~¥0.0588 at the prices above, vs Claude Code's `b03` ¥0.72 on this endpoint).

### Honest bottom line
- We have **not** yet demonstrated statistical "domination" of Claude Code. What we *have* measured (n=1 per task) is:
  - Much faster execution and far lower input tokens on 3D/Blender and Godot tasks on this endpoint (3D/game sum of runtimes 254.8s vs 1274.1s for Claude Code), with Agora's total runtime sum dropping from **1321.1s to 748.7s** and total tool calls dropping from **236 to 79**.
  - Elimination of the worst backend iteration-cap loops (`k02` 60→12 iterations, `k01` 46→19), and all 6 after-arm tasks finishing cleanly (`ok_flag=True`, 6/6 clean finish vs 5/6 baseline).
  - Remaining gaps: Claude Code still wins `k01` on speed and tool economy (111.4s / 5 tools vs Agora 321.2s / 33 tools), and on the pre-hotfix paired run Claude Code's oracle pass rate was 6/6 vs Agora's 5/6 (with post-hotfix `b03` passing in a separate non-paired probe). Domain verification exiting 0 cannot guarantee every numeric constraint is right; multi-seed runs (`n>=3`) with Wilson confidence intervals are tracked in [issue #6](https://github.com/yoyo636/agora/issues/6).

## 5. Three-way same-model comparison: Agora vs Claude Code vs Kimi Code (n=1, 2026-12-31)

Same model (`sensenova-6.9-flash`, `https://token.sensenova.cn`), same `budget_tokens=8000`, context window
`200,000`, max output `16,384`, same 6 arena tasks, same hidden oracles, fresh workspaces and agent state per run,
prices `1 / 0.1 / 4` CNY per 1M tokens (`input / cache_read / output`). Raw sanitized results:
[`benchmarks/results/2026-12-31-threeway/`](../benchmarks/results/2026-12-31-threeway/).

- **Agora**: native Anthropic Messages protocol client (`--protocol anthropic --think-budget 8000 --model-tier auto`).
- **Claude Code** `2.1.178`: through `anthropic_compat_shim.py` (thinking `adaptive` → `enabled` + `8000`), default temperature.
- **Kimi Code CLI** `2.10.0`: prompt mode `-p --model sensenova/sensenova-6.9-flash --output-format stream-json` against the
  provider's OpenAI-compatible endpoint, isolated `KIMI_CODE_HOME` + `HOME` (no user skills, no `~/.agents/AGENTS.md`),
  its own system prompt/tools/thinking default; token usage summed from `usage.record` events in its session `wire.jsonl`.
- All three arms ran concurrently per task (same wall-clock conditions); seed 1 only (n=1 per task).

| Arm | Oracle pass (95% Wilson CI) | Clean finish | Mean wall (s) | Tool calls | Input / Cache-read / Output tokens | Est. cost (CNY) | Cost per passing task (CNY) |
|---|---:|---:|---:|---:|---|---:|---:|
| Agora | 6/6 (100.0%, 61.0%–100.0%) | 6/6 | 116.0 | 52 | 185,530 / 119,296 / 27,381 | 0.3070 | 0.0512 |
| Claude Code | 5/6 (83.3%, 43.6%–97.0%) | 5/6 | 214.3 | 68 | 1,338,868 / 0 / 40,360 | 1.5003 | 0.3001 |
| Kimi Code | 5/6 (83.3%, 43.6%–97.0%) | 6/6 | 140.2 | 56 | 513,444 / 705,536 / 54,144 | 0.8006 | 0.1601 |

Per-task outcomes:

| Task | Agora | Claude Code | Kimi Code |
|---|---|---|---|
| k01_idempotent_charges | PASS 205.8s / 13 tools | PASS 65.2s / 5 | PASS 57.5s / 4 |
| k02_atomic_transfers | PASS 109.0s / 6 | **FAIL** 114.9s / 7 | PASS 57.5s / 5 |
| b02_manifold_cup | PASS 65.6s / 10 | PASS 600.0s (timeout) / 17 | **FAIL** 267.9s / 9 |
| b03_material_render | PASS 210.0s / 6 | PASS 346.3s / 24 | PASS 236.3s / 14 |
| g01_player_controller | PASS 61.2s / 9 | PASS 92.7s / 9 | PASS 106.2s / 11 |
| g02_asset_pipeline | PASS 44.6s / 8 | PASS 66.6s / 6 | PASS 115.6s / 13 |

Paired outcomes: Agora vs Claude Code — both pass 5, only Agora 1 (`k02`), only Claude Code 0; Agora vs Kimi Code —
both pass 5, only Agora 1 (`b02`), only Kimi Code 0; Claude Code vs Kimi Code — both pass 4, only Claude Code 1 (`k02`),
only Kimi Code 1 (`b02`).

What this does and does not say:

- On this single-seed run Agora passed all 6 oracle checks with the lowest total estimated cost (¥0.307 vs ¥0.801
  Kimi Code vs ¥1.500 Claude Code) and the fewest tool calls. Claude Code failed the `k02` oracle while timing out on `b02`
  (its artifacts still passed the `b02` oracle); Kimi Code was cleanly finished on all 6 (5/6 oracle; `b02` failed the oracle)
  and was the fastest arm on both backend transfer tasks.
- **n=1 per task with wide Wilson intervals** (e.g. 6/6 → 61%–100%): these are directional numbers, not statistical proof.
  Known asymmetries: temperature (Agora profile `0.15` vs Claude Code/Kimi Code defaults), system prompt/tool schemas,
  Kimi Code's own thinking default and token accounting (`inputOther` + `inputCacheCreation` mapped to `input_tokens`,
  `inputCacheRead` to `cache_read_input_tokens`), and the compat shim in front of Claude Code.
- The `kimi` arm is reproducible with `benchmarks/ab_compare.py --arms agora,claude,kimi --kimi-model sensenova/sensenova-6.9-flash`
  (requires the Kimi Code CLI plus a Kimi Code config with that model/provider configured).

## 6. How to reproduce

See [`benchmarks/README.md`](../benchmarks/README.md) for exact commands (`benchmarks/anthropic_compat_shim.py`, `benchmarks/ab_compare.py`) and use `python3 benchmarks/summarize_results.py <results_dir> --prices 1,0.1,4` to regenerate Markdown tables from any result directory. To submit a run on your own machine or model, use the [Benchmark report issue template](https://github.com/yoyo636/agora/issues/new?template=benchmark.yml) — runs where Agora loses are just as valuable.

## 7. Cross-session learning transfer A/B (#8)

Question: do lessons mined in task subset A actually help on **held-out** tasks of the same domains? Script: `benchmarks/learning_transfer.py`; raw results: `benchmarks/results/2026-12-31-learning-ab/` (`SUMMARY.md`, `summary.json`, `records.json`, `mined.json`). Lesson excerpts in the published JSON are redacted (they quote raw tool error output that can contain local paths and usernames).

**Protocol.** Mining phase: one persistent agent home ran `k01_idempotent_charges`, `b01_crate_export`, `g01_player_controller` with the real `agora code` CLI (all three oracle pass: 126.5s / 11 iters / ¥0.1053, 26.5s / 5 iters / ¥0.0222, 64.7s / 9 iters / ¥0.0487). Evaluation phase: `k03_authz_injection`, `b04_fence_array`, `g02_asset_pipeline` × seeds 1,2,3 × 2 arms = 18 runs, interleaved with a deterministic shuffle (`--order-seed 0`). Same model and budgets as sections 2–5: `sensenova-6.9-flash`, `--protocol anthropic`, thinking budget `8000`, context `200000`, max out `16384`, `--model-tier auto` (temperature `0.15`), prices ¥1 / ¥0.1 / ¥4 per 1M tokens. **Control** = fresh empty home per run. **Treatment** = fresh home carrying only the mined procedure skills (`skills/`) copied from the mining home; same prompt apart from the injected lesson text.

**Mined lessons (2):** `repair_Bash` ("Avoid known Bash failures") and `repair_Edit` ("Avoid known Edit failures") — generic tool-repair procedures, not task-class playbooks.

| Arm | Oracle pass (95% Wilson CI) | Clean finish | Mean wall (s) | Mean iters | Mean tools | Mean in / cache / out tokens | Est. cost, 9 runs (CNY) | Cost per pass (CNY) |
|---|---:|---:|---:|---:|---:|---|---:|---:|
| Control (fresh home) | 9/9 (100%, 70.1%–100%) | 9/9 | 62.7 | 8.11 | 9.00 | 34,141 / 19,399 / 3,623 | 0.4551 | 0.0506 |
| Treatment (mined lessons) | 9/9 (100%, 70.1%–100%) | 9/9 | 72.2 | 9.44 | 10.44 | 38,507 / 30,948 / 4,296 | 0.5291 | 0.0588 |

Paired outcomes over 9 same-(task, seed) pairs: both pass 9, only treatment 0, only control 0, neither 0.

**Was any injected lesson heeded?** Coarse proxy = no tool error matching the warned failure signature in that run. `repair_Bash`: injected in 9 treatment runs, warned failure hit 0 times (9 runs without trigger). `repair_Edit`: 1 run still hit it (2 trigger hits), 8 runs without trigger.

**Honest bottom line.** On this held-out set the mined lessons produced **no measurable improvement**: both arms passed 9/9 (ceiling effect — this model already solves these tasks cleanly without lessons), while treatment cost ~16% more (¥0.529 vs ¥0.455), ran ~15% longer (72.2s vs 62.7s) and used ~16% more tool calls (10.44 vs 9.00). Two confounds are both real and both stated: (a) the treatment system prompt is longer by the injected lesson text, which raises input tokens; (b) the mining phase only yielded generic repair procedures (`repair_*`), not the task-class specialist procedures #8 originally aimed at — so this run tests the weakest form of transfer. Caveats: n=3 seeds, one model, one mining pass; the ceiling effect hides any benefit that a harder or unseen task class might show. Reproduce with `python3 benchmarks/learning_transfer.py --out benchmarks/results/<dir> --seeds 1,2,3` (see `benchmarks/README.md`).

## 8. Multi-seed paired run (n=3) — Agora vs Claude Code (#6)

Question: does the n=1 direction in section 5 survive seed variance? Script: `benchmarks/ab_compare.py --seeds 1,2,3`; raw results: `benchmarks/results/2026-12-31-multiseed/` (`SUMMARY.md`, `summary.json`, `run_metadata.json`, per-task JSON — local machine paths are scrubbed to `<tmp>` / `/Users/<user>` on write since this run).

**Protocol.** Three tasks (`k01_idempotent_charges`, `b02_manifold_cup`, `g02_asset_pipeline`) × seeds 1,2,3 = 9 paired runs per arm (18 runs), executed sequentially in a deterministic interleaved order. Same model and budgets as sections 2–5: `sensenova-6.9-flash`, `--protocol anthropic`, thinking budget 8000, context 200000, max out 16384, `--model-tier auto`, effort medium, prices ¥1 input / ¥0.1 cache-read / ¥4 output per 1M tokens (recorded in metadata). Claude Code 2.1.178 goes through `anthropic_compat_shim.py` on `127.0.0.1:18999`; its temperature is the endpoint default while Agora uses the profile temperature (0.15) — both listed in `residual_asymmetries` in `run_metadata.json`.

**Aggregate (95% Wilson CI over 9 runs per arm):**

| Arm | Oracle pass | Clean finish | Mean wall (s) | Tool calls | Input / cache-read / output tokens | Est. cost, 9 runs (CNY) | Cost per passing task (CNY) |
|---|---:|---:|---:|---:|---|---:|---:|
| Agora | 9/9 (100%, 70.1%–100%) | 9/9 | 97.4 | 98 | 306,405 / 242,176 / 41,021 | 0.4947 | 0.0550 |
| Claude Code 2.1.178 | 9/9 (100%, 70.1%–100%) | 9/9 | 197.7 | 81 | 2,697,093 / 0 / 92,740 | 3.0681 | 0.3409 |

Paired outcomes over the 9 same-(task, seed) pairs: both pass 9, only Agora 0, only Claude Code 0, neither 0.

**Per task (3 seeds each):**

| Task | Agora: pass / mean wall / est. cost | Claude Code: pass / mean wall / est. cost |
|---|---|---|
| `k01_idempotent_charges` | 3/3, 90.0 s, ¥0.1811 | 3/3, 93.2 s, ¥0.5346 |
| `b02_manifold_cup` | 3/3, 118.1 s, ¥0.1313 | 3/3, 423.7 s, ¥2.0435 |
| `g02_asset_pipeline` | 3/3, 84.0 s, ¥0.1825 | 3/3, 76.1 s, ¥0.4900 |

**Honest reading.** This is a ceiling sample, not a win: both arms pass every run, and n=9 only pins the pass rate inside 70.1%–100%. What the paired seeds do show is stability of the cost and latency gap: Agora's estimated cost is ~6.2× lower overall (¥0.4947 vs ¥3.0681; ¥0.0550 vs ¥0.3409 per passing task) and its mean wall time ~2× shorter, with Claude Code faster on one task (`g02`, 76.1 s vs 84.0 s) and Agora using more tool calls overall (98 vs 81). Token-accounting caveat: the gateway reports `cache_read = 0` for Claude Code, so its cost estimate bills all 2.70M input tokens at full price; Agora's 242k cache-read tokens come from its own prompt-cache breakpoints. The provider's actual bill may therefore differ in either direction, and this is a harness-level estimate, not a billing statement. Coverage caveat: 3 of the 30 arena tasks are measured in this batch; a second batch (§10) adds `k02`, `k04` and `g01`, so 6 of 30 are measured at n=3 and the remaining tasks (`k03`, `k09`, `k15`–`k19`, `b01`, `b03`–`b05`, `b10`–`b14`, `g03`, `g05`–`g07`, `g09`–`g12`) are still pending.

Reproduce (start the shim first, export `AGORA_LLM_API_KEY`):

```bash
python3 benchmarks/anthropic_compat_shim.py --port 18999 --upstream https://token.sensenova.cn --budget 8000 &
python3 benchmarks/ab_compare.py --tasks k01_idempotent_charges b02_manifold_cup g02_asset_pipeline \
    --seeds 1,2,3 --arms agora,claude --claude-base-url http://127.0.0.1:18999 \
    --prices 1,0.1,4 --out benchmarks/results/2026-12-31-multiseed
```

## 9. Fixed per-turn prompt footprint (offline, zero cost)

Question: before any task-specific content, how much input does each harness send on **every** turn? Script: `benchmarks/prompt_footprint.py`; raw result: `benchmarks/results/2027-01-01-prompt-footprint/footprint.json` (with `SUMMARY.md`). Both CLIs ran once on the identical task prompt against a local stub (`127.0.0.1`) that records the first request body and answers HTTP 400 — no model is called, the run costs ¥0 and the counts are deterministic across repeats. Model id, tier detection and prices match §8 (`sensenova-6.9-flash` → `tier=medium`, 17 active tools + 9 deferred, ¥1 / ¥0.1 / ¥4 per 1M input / cache-read / output tokens).

| Metric | Agora | Claude Code 2.1.178 | Ratio |
|---|---:|---:|---:|
| Main-turn request body | 12,420 B | 93,497 B | 7.5× smaller |
| System prompt | 4,025 chars ≈ 1,007 tok | 5,942 chars ≈ 1,486 tok | 1.5× smaller |
| Tools declared | 17 | 26 | — |
| Tool schemas | ≈ 1,969 tok | ≈ 20,261 tok | 10.3× smaller |
| Fixed overhead per turn (system + tools) | ≈ 2,976 tok | ≈ 21,747 tok | 7.3× smaller |
| `cache_control` markers | 3 | 3 | same |
| Requests before first turn | 1 | 2 (extra 2,275 B, tool-less preflight) | — |
| Time to first request | 0.25 s | 0.25 s | — |

**Cost effect.** At the §8 prices, the fixed overhead alone costs ¥0.00298 (Agora) vs ¥0.02175 (Claude Code) on an uncached turn, and ¥0.00030 vs ¥0.00217 on a cached one. For a 20-turn session with one uncached first turn plus 19 cached turns that is ≈ ¥0.0086 vs ≈ ¥0.0630 — **7.3× cheaper fixed input even when both arms use prompt caching**, so the gap in §8 is not an artifact of cache accounting. It also explains the smaller first-byte delay budget: both harnesses reach their first request in ~0.25 s on this machine, and Agora spends it on 12 KB of payload instead of 93 KB.

**Honest caveats.** Token numbers are character-based estimates (`ceil(chars/4)`); exact character/byte counts are reported per component in the JSON so any tokenizer can recompute. This measures fixed input overhead only — not capability or per-task success (those are §7–§8). Claude Code's own accounting also shows its prompt as cacheable, and a gateway that reports `cache_read = 0` bills its full size as fresh input, which is the accounting asymmetry noted in §8. Reproduce with `python3 benchmarks/prompt_footprint.py --model sensenova-6.9-flash --out <dir>` (needs only a local stub, no API key).

## 10. Second n=3 batch — 3 more tasks (k02, k04, g01; 2027-01-01)

Same protocol, model, shim, budgets and prices as §8 (`sensenova-6.9-flash`, `--protocol anthropic`, thinking budget `8000`, context `200000`, max out `16384`, `--model-tier auto`, Claude Code 2.1.178 via `anthropic_compat_shim.py`, prices ¥1 / ¥0.1 / ¥4 per 1M input / cache-read / output). Tasks: `k02_atomic_transfers` (backend, hard), `k04_cursor_pagination` (backend, core), `g01_player_controller` (game, core) × seeds 1,2,3 = 9 paired runs per arm. Raw: `benchmarks/results/2027-01-01-multiseed-b2/` (`SUMMARY.md`, `summary.json`, per-task JSONs, `run_metadata.json`); each (task, seed) pair ran in its own invocation and the per-seed part files were merged byte-for-byte, nothing re-scored.

| Task | Oracle pass (Agora / Claude) | Mean wall Agora / Claude (s) | Est. cost Agora / Claude (CNY, 3 seeds) |
|---|---:|---:|---:|
| `k02_atomic_transfers` | 3/3 / 3/3 | 117.4 / 128.8 | 0.2709 / 0.8394 |
| `k04_cursor_pagination` | 3/3 / 3/3 | 124.9 / 98.7 | 0.3146 / 0.6821 |
| `g01_player_controller` | 3/3 / 3/3 | 74.1 / 181.5 | 0.1822 / 0.8436 |
| **Aggregate (9 runs per arm)** | **9/9 / 9/9** | **105.5 / 136.4** | **0.7677 / 2.3651** |

Per passing task the estimate is ¥0.0853 (Agora) vs ¥0.2628 (Claude Code) — **3.1× lower**; tool calls 135 vs 68 (Agora calls more tools); input / cache-read / output tokens 455,554 / 489,984 / 65,787 vs 2,022,558 / 0 / 85,630. Combined with §8 across all 6 measured tasks (18 paired runs per arm): both arms pass 18/18, total estimated cost ¥1.2624 vs ¥5.4332 (**4.3× lower**).

**Honest reading.** Still a ceiling sample: every seed passed on both arms, so n=18 only pins the pass rate inside 84%–100% (Wilson) and says nothing about a capability win. What it does show is that the cost and latency gap holds on three fresh task classes (a concurrency ledger, keyset pagination, a Godot controller): Agora is cheaper on all three, faster on two (`k02`, `g01`) and slower on `k04`; Claude Code was faster on `k04` (98.7 s vs 124.9 s) and much slower on `g01` (one seed took 410.5 s). The gateway still reports `cache_read = 0` for Claude Code, so its cost is billed at full input price — the same accounting caveat as §8. Reproducing with `--seeds 1,2,3` in one invocation on a machine without the 10-minute sandbox capability limit runs the full 9-job matrix unattended.

**Runs excluded (stated, not hidden).** An earlier attempt at `b03_material_render` seed 1 completed both arms (Agora pass 78.3 s / 11 tools, Claude Code pass 1577.0 s / 57 tools) but the harness process was killed by a local sandbox execution-capability expiry before it wrote its result JSON, so that pair is excluded from every table and was not re-run. `b03` therefore remains unmeasured at n=3. The same expiry also exposed a real defect in `benchmarks/anthropic_compat_shim.py`: a failed log append took down in-flight proxy requests; the log write is now best-effort (`try/except` + `OSError`-safe client writes).

## 11. Third n=3 batch — hard tasks (k09, g12) plus k15 at n=2 (2027-01-01)

Same protocol, model, shim, budgets and prices as §8/§10. Tasks: `k09_conditional_etag` (backend, hard), `g12_checkpoint_respawn` (game, hard) × seeds 1,2,3 and `k15_soft_delete_reuse` (backend, core) × seeds 1,2 — 8 paired runs per arm. Raw: `benchmarks/results/2027-01-01-multiseed-b3/`. Why only 2 seeds for `k15` is stated below, not hidden.

| Task | Oracle pass (Agora / Claude) | Clean finish (Agora / Claude) | Mean wall Agora / Claude (s) | Est. cost Agora / Claude (CNY) |
|---|---:|---:|---:|---:|
| `k09_conditional_etag` | 3/3 / 3/3 | 3/3 / 3/3 | 130.2 / 122.7 | 0.3204 / 0.7298 |
| `g12_checkpoint_respawn` | 3/3 / 3/3 | 3/3 / 2/3 | 175.0 / 609.6 | 0.3807 / 1.5222 |
| `k15_soft_delete_reuse` (2 seeds) | 2/2 / 2/2 | 2/2 / 2/2 | 93.3 / 159.6 | 0.1321 / 0.7267 |
| **Aggregate (8 runs per arm)** | **8/8 / 8/8** | **8/8 / 7/8** | **137.8 / 314.5** | **0.8331 / 2.9787** |

**First non-ceiling signal.** On `g12_checkpoint_respawn` seed 2 Claude Code hit the 900 s wall-clock timeout (`timed_out`, 30 tool calls) after still getting the oracle to pass; Agora finished the same task in 186.8 s. So both arms still pass the oracle on every pair (8/8), but **Agora delivered 8/8 clean finishes vs Claude Code's 7/8**, and its mean wall time is 2.3× shorter (137.8 s vs 314.5 s) — driven by `g12` (175.0 s vs 609.6 s) where the game-scene edits were slow for Claude Code. Estimated cost is 3.6× lower (¥0.8331 vs ¥2.9787; ¥0.1041 vs ¥0.3723 per passing task). Caveats: (a) Claude Code's cost total covers 7 runs because the timed-out run reports `n/a` tokens — a lower bound, not an exact sum; (b) the `cache_read = 0` gateway accounting caveat applies as in §8; (c) Agora still uses more tool calls on `k15` (14/9 vs 6/13) but fewer on `g12` (15/19/15 vs 12/30/21).

**Excluded runs (stated).** `k15_soft_delete_reuse` seed 3 was attempted twice; both attempts wedged inside the local sandbox (the harness process stopped making progress and was killed after 31 min and 12 min, no result JSON written), so `k15` is reported at n=2 only and seed 3 was not counted. `b03_material_render` (from §10) remains unmeasured.

**Cumulative across §8, §10 and §11:** 3 batches, 26 paired runs per arm, 8 tasks measured at n=3 (`k01`, `k02`, `k04`, `b02`, `g01`, `g02`, `k09`, `g12`) plus `k15` at n=2 → 9 of 30 arena tasks have multi-seed data. Oracle pass: Agora 26/26, Claude Code 26/26; clean finish: Agora 26/26, Claude Code 25/26; total estimated cost: Agora ¥2.0955 vs Claude Code ¥8.4119 (**4.0× lower**). Still not a capability claim on hard coding tasks — this model pair mostly converges — but the reliability, latency and cost gap is now measured on nine task classes instead of three.

## 12. #8 follow-up — task-class procedures, mined and injected per class (2027-01-01)

Question: §7 mined only generic tool-repair rules (`repair_Bash`, `repair_Edit`) and found no transfer. Can Agora mine **task-class specialist procedures** from successful sessions and inject each one **only into sessions of the same task class**, and does that change held-out outcomes? Script: `benchmarks/learning_transfer.py`; raw results: `benchmarks/results/2027-01-01-learning-followup/` (`SUMMARY.md`, `summary.json`, `records.json`, `mined.json`).

**What changed (new behavior).** (a) `classify_task(task, domain)` maps the task text to a task class — `backend/http-service` (`app.py --port`), `backend/sqlite-migration`, `blender/build-script` (`build.py`), `game/godot-project` (`project.godot`), else `<domain>/general`. (b) After a **successful** session, `agora code` distils a procedure from the step trace (`procedure_from_steps`): base names of files changed, the working order of tool calls, which verification tools ran **after the last edit** (and how many times), and any mid-run recovery (`Edit failed 2 time(s) then succeeded (first error: …)`); local paths are rewritten to `<path>` so nothing machine-specific is stored. Failed or empty sessions produce nothing. (c) `promote_task_procedure` stores it as `taskclass_<class>` and is idempotent on identical body, bumping the version when the body changes. (d) `procedures_text(..., task_class)` injects a class-scoped skill only when the session's class matches; generic `lesson_*` rules still apply everywhere.

**Mining phase** (one persistent home; `--resume-mining` reused an earlier pass on `k01`): `k01_idempotent_charges` reused (oracle pass), `b01_crate_export` oracle pass in 23 s / 5 iters, `g01_player_controller` oracle pass in 83 s / 16 iters. Outcome: 5 procedures — generic `repair_Bash`, `repair_Edit`, plus **3 task-class procedures** `taskclass_backend_http_service`, `taskclass_blender_build_script`, `taskclass_game_godot_project`.

**Held-out evaluation.** Tasks matched to those classes: `k18_job_lease_queue` (`backend/http-service`), `b14_turntable` (`blender/build-script`), `g12_checkpoint_respawn` (`game/godot-project`) × seeds 1,2,3 × 2 arms = 18 runs, deterministic interleaved order (`--order-seed 0`), same model/budgets/prices as §8 (`sensenova-6.9-flash`, anthropic protocol, think budget 8000, context 200000, max out 16384, `--model-tier auto`, temperature 0.15, prices ¥1 / ¥0.1 / ¥4 per 1M). Control = fresh empty home; treatment = fresh home carrying the 5 mined procedures.

| Arm | Oracle pass (95% Wilson CI) | Clean finish | Mean wall (s) | Mean iters | Mean tools | Mean in / cache / out tokens | Est. cost, 9 runs (CNY) | Cost per pass (CNY) |
|---|---:|---:|---:|---:|---:|---|---:|---:|
| Control (fresh home) | 9/9 (100%, 70.1%–100%) | 9/9 | 112.5 | 11.56 | 13.22 | 63,158 / 45,056 / 10,914 | 1.0019 | 0.1113 |
| Treatment (mined procedures) | 9/9 (100%, 70.1%–100%) | 9/9 | 112.9 | 10.44 | 12.00 | 51,526 / 42,325 / 10,798 | 0.8906 | 0.0990 |

Paired outcomes over 9 same-(task, seed) pairs: both pass 9, only treatment 0, only control 0, neither 0.

| Task (class) | Oracle pass (control / treatment) | Mean wall control / treatment (s) | Est. cost control / treatment (CNY) |
|---|---:|---:|---:|
| `k18_job_lease_queue` (`backend/http-service`) | 3/3 / 3/3 | 121.0 / 88.2 | 0.3899 / 0.2915 |
| `b14_turntable` (`blender/build-script`) | 3/3 / 3/3 | 67.6 / 93.8 | 0.1812 / 0.2060 |
| `g12_checkpoint_respawn` (`game/godot-project`) | 3/3 / 3/3 | 149.0 / 156.8 | 0.4308 / 0.3931 |

**Was any injected lesson heeded?** Coarse proxy as in §7 (absence of the warned failure signature in tool errors): `repair_Bash` injected 9 / still hit 0; `repair_Edit` injected 9 / still hit 2 (2 hits); the three `taskclass_*` procedures injected 9 each and their trigger signatures never appeared (9/9 runs without trigger) — but they are procedure playbooks, not error-response rules, so that proxy says little about whether the steps were followed. What the numbers do show is budget: treatment used 9.7% fewer iterations, 9.2% fewer tool calls and 18.4% fewer input tokens (despite a longer system prompt), and 11.1% lower estimated cost, with the same pass rate and the same mean wall time. Split by class the direction is mixed: `k18` was faster and cheaper under treatment (2 of 3 seeds), `b14` was **slower on all three seeds** (72.2/106.0/103.1 vs 53.1/77.4/72.2 s), `g12` mixed and cheaper overall.

**Honest bottom line.** Still a ceiling sample — both arms pass 9/9, so this is **not** a capability win, and n=3 per class cannot separate the class procedure from run-to-run variance. It does confirm the mechanism end to end (class-scoped procedures are mined from real sessions and only reach matching tasks) and shows the first non-null efficiency signal for transfer on held-out tasks (cheaper, fewer tools, fewer iterations) without a cost in pass rate. Confounds unchanged from §7: the treatment prompt is longer by the injected text; mining came from one pass on three tasks; the proxy for "heeded" is coarse.

**Transport reliability found while running this A/B (fixed in the client).** The gateway holds the HTTP connection open after the final SSE event, so reading to EOF could block forever; the client now stops at the protocol terminator (`message_stop` / `[DONE]` / Ollama `done: true`). Streams that stall server-side while still sending pings or empty deltas also hung sessions: a watchdog now tracks *content* progress only (non-empty text/thinking/tool-json deltas and block boundaries), aborts after `idle_limit` (≥ `llm-timeout`) or a wall cap of 4× `idle_limit` (120–1800 s), shuts the raw socket down so the blocked read fails, turns that into a retryable `TimeoutError`, and retries a stalled request once instead of six times. Covered by `tests/test_anthropic_client.py` (24 tests). One `g12` seed-3 control run was killed at 200 s by a deliberately tight experimental harness `--run-timeout`, which is a harness artifact, not a task failure; that record was removed and the run repeated to completion (202.5 s, oracle pass, clean finish). All 18 recorded runs above finished cleanly with `model finished` or `verified (stopped after verification plateau)` — none timed out and none ended in `llm_error`.

Reproduce (export `AGORA_LLM_API_KEY`; mining then evaluation):

```bash
python3 benchmarks/learning_transfer.py --out benchmarks/results/2027-01-01-learning-followup --seeds 1,2,3
# resumable phases used on the sandboxed machine (10-minute capability limit):
python3 benchmarks/learning_transfer.py --out benchmarks/results/2027-01-01-learning-followup --mine-only --resume-mining
python3 benchmarks/learning_transfer.py --out benchmarks/results/2027-01-01-learning-followup --skip-mining --resume-eval --max-runs 1 --seeds 1,2,3 --llm-timeout 30
```

## 13. Live vision feedback A/B — `ViewImage` vs text-only statistics (#7) (2027-01-02)

Question: #7 shipped a vision feedback loop (`ViewImage` attaches a PNG/JPEG to the next request; `--vision auto|on|off`), but the live benchmark note was still pending. Can the model actually look at a render, and does looking help compared with the text-only tools (`ImageStats`, `BlenderRender`'s pixel summary, plain `Bash`)? Script: `benchmarks/vision_live.py`; task, oracle and reference image: `benchmarks/vision_live/`; raw results: `benchmarks/results/2027-01-02-vision-live/` (`SUMMARY.md`, `summary.json`, `records.json`).

**Vision really works on this gateway.** The endpoint's `/v1/models` lists image input for `sensenova-6.9-flash` (and `sensenova-6.8-flash-lite`), and a direct probe confirms it on both wire protocols: a 256×256 PNG (green bar top, red circle left, blue square bottom right) sent as an OpenAI `image_url` data URL and as an Anthropic `image` block was described correctly (shape, colour, position for all three) by both models. An earlier note in this repo assumed the gateway was text-only; that was wrong.

**Task (`v01_match_reference`).** `build.py` builds four-colour emission blocks under an orthographic camera and renders `out/render.png` (480×360). The starter renders three blocks with the wrong colours at the wrong positions; `reference.png` shows the target (four blocks: red top-left, green top-right, blue bottom-left, yellow bottom-right). The prompt never describes the layout — it only says the render must match `reference.png` — so the reference image is the only source of truth. The hidden oracle (`benchmarks/vision_live/oracle.py`) deletes any stale `out/render.png`, re-runs `build.py` under Blender itself (a copied PNG cannot pass), decodes both PNGs with pure stdlib, classifies 432 probe pixels into colour classes (nearest prototype) and requires ≥ 97% agreement plus all four block centres correct. Self-check: the starter fails (45/432 mismatches, 89.58%), the golden script passes at 100%.

**Protocol.** 1 task × seeds 1,2,3 × 2 arms = 6 runs, deterministic shuffled order (`--order-seed 0`), fresh home + fresh workspace copy per run. Same model/budgets/prices as §8/§12 (`sensenova-6.9-flash`, anthropic protocol, think budget 8000, context 200000, max out 16384, `--model-tier auto`, temperature 0.15, prices ¥1 / ¥0.1 / ¥4 per 1M, `--domain blender`, `--llm-timeout 120`, 40-iteration cap). The only difference: `--vision on` (ViewImage available) vs `--vision off` (text-only; ViewImage refused, ImageStats/BlenderRender/Bash remain).

| Arm | Oracle pass | Clean finish | Mean wall (s) | Mean iters | Mean tools | Images attached | Mean cost (CNY) | Total 3 runs (CNY) |
|---|---:|---:|---:|---:|---:|---:|---:|---:|
| vision-on (`--vision on`) | 3/3 | 3/3 | 107.5 | 10.33 | 12.33 | 4 | 0.0907 | 0.2721 |
| vision-off (`--vision off`) | 3/3 | 3/3 | 149.3 | 18.67 | 20.33 | 0 | 0.1617 | 0.4852 |

Paired outcomes over seeds 1,2,3: both pass 3, only vision-on 0, only vision-off 0, neither 0. Tool totals across the 3 runs — vision-on: `Bash` 16, `ViewImage` 4 (all attached), `BlenderRun` 4, `Write` 4, `Edit` 3, `ToolLoad` 3, `Read` 3; vision-off: `Bash` 26, `BlenderRun` 7, `Write` 9, `Edit` 5, `ViewImage` 3 (all refused as disabled, 0 images attached), `ImageStats` 2, `BlenderInspect` 1, `BlenderRender` 1, `ToolLoad` 3, `Read` 4.

**What the text-only arm actually did** (inspected on a kept extra run, not one of the six): it first tried `ViewImage`, got `ViewImage is disabled because the active model profile has no vision support (or --vision off was set)`, queried `ImageStats` (global mean colour only), then wrote two pure-stdlib PNG analysis scripts via `Write`+`Bash` — decode + connected components + subpixel world coordinates — to recover the reference layout numerically, edited `build.py`, re-rendered with `BlenderRun` and compared. So the task is solvable without eyes, at the price of writing your own image-analysis code and roughly eight extra iterations.

**Honest bottom line.** Same pass rate (both arms 3/3, single task, n=3 per arm — still a ceiling sample, so this is **not** a pass-rate win). What it does measure is the cost of seeing: direct vision cut iterations by 44.7%, tool calls by 39.3%, estimated cost by 43.9% (¥0.0907 vs ¥0.1617 per run) and wall time by 28.0%, for the same verified result and fewer input tokens (mean 45.9k vs 96.7k). Combined with the pre-run probe (the model described shapes it could only know from the attached pixels), this is live evidence that the `ViewImage` path works end to end on a real endpoint and substitutes for writing bespoke image decoders. Residual asymmetries: the vision-off arm keeps ImageStats/BlenderRender/Bash (it can write its own decoder, as one run did); the oracle checks a flat colour layout, not shading or aesthetics; one task, three seeds per arm.

Reproduce (export `AGORA_LLM_API_KEY`):

```bash
python3 benchmarks/vision_live.py --out benchmarks/results/2027-01-02-vision-live --seeds 1,2,3 --arms on,off
# resumable on a sandboxed machine:
python3 benchmarks/vision_live.py --out benchmarks/results/2027-01-02-vision-live --seeds 1,2,3 --arms on,off --resume --max-runs 2
python3 benchmarks/vision_live/oracle.py --workspace <dir> --reference benchmarks/vision_live/seed/reference.png
```

## 14. First pass-rate win — paired A/B on a non-ceiling task, `g13_game_loop` (2027-01-02)

Question: every paired A/B so far (§7, §8, §10–§13) landed on ceiling samples — both arms passed everything, so **pass rate never separated the arms**. The three multi-step tasks added for ROADMAP M2 (33 tasks total in `training/tasks/`) exist to break that ceiling; `g13_game_loop` already failed a single-seed Agora probe. Does Agora beat Claude Code **on pass rate** when the task is hard enough to fail? Script: `benchmarks/ab_compare.py`; raw results: `benchmarks/results/2027-01-02-g13-ab/` (`SUMMARY.md`, `summary.json`, `g13_game_loop.json`).

**Protocol.** 1 task × seeds 1,2,3 × 2 arms = 3 paired runs per arm (6 runs), deterministic shuffled order (`--order-seed 0`), fresh home + fresh workspace per run, identical oracle and 900 s wall-clock timeout for both arms. Same model/budgets/prices as §8/§12/§13 (`sensenova-6.9-flash`, anthropic protocol, think budget 8000, context 200000, max out 16384, `--model-tier auto`, prices ¥1 / ¥0.1 / ¥4 per 1M; Claude Code through the compat shim on `127.0.0.1:18999`, Agora directly, `--max-iterations 60`).

| Arm | Oracle pass (95% Wilson CI) | Clean finish | Mean wall (s) | Tool calls | In / cache / out tokens (3 runs) | Est. cost, passing runs (CNY) | Cost per pass (CNY) |
|---|---:|---:|---:|---:|---|---:|---:|
| Agora | **3/3 (100%, CI 43.9%–100%)** | 3/3 | 189.3 | 52 | 212,583 / 228,864 / 52,934 | 0.4472 | **0.1491** |
| Claude Code | 2/3 (66.7%, CI 20.8%–93.8%) | 2/3 | 609.1 | 75 | 1,550,672 / 0 / 64,420 | 1.8084 (2 runs) | 0.9042 |

Paired outcomes over the 3 same-seed pairs: both pass 2, **only Agora 1**, only Claude Code 0, neither 0.

| Seed | Agora | Claude Code |
|---:|---|---|
| 1 | PASS 137.0 s / 17 tools / ¥0.109 | **FAIL** 294.4 s / 20 tools / ¥0.620 |
| 2 | PASS 177.5 s / 19 tools / ¥0.180 | PASS 632.9 s / 18 tools / ¥1.188 |
| 3 | PASS 253.4 s / 16 tools / ¥0.158 | PASS but **timed out at the 900 s wall** (37 tools; usage n/a) |

**Honest bottom line.** This is the first paired A/B where pass rate separates the arms: Agora 3/3 vs Claude Code 2/3, with the one pair-split in Agora's favour (seed 1: Agora passed in 137 s while Claude Code finished "successfully" but its game had no game-over immunity — the exact contract the oracle measures). Agora was also faster on all three pairs (3.2× mean wall) and ≈ 6× cheaper per passing task. **But n=3 on a single task cannot establish significance** — the Wilson intervals overlap (43.9–100% vs 20.8–93.8%), and one task was chosen because a probe already failed it, which is a selection effect in Agora's favour to be aware of (both arms ran the same unmodified task though, and Claude Code still failed a seed Agora passed). Treating this as **first supporting evidence, not proof**; the instrument now exists, and widening to more non-ceiling tasks/seeds is the way to tighten it.

Reproduce (export `AGORA_LLM_API_KEY`; start the shim first for the Claude arm):

```bash
python3 benchmarks/anthropic_compat_shim.py --port 18999 --upstream https://token.sensenova.cn --budget 8000 &
python3 benchmarks/ab_compare.py --tasks g13_game_loop --seeds 1,2,3 --arms agora,claude \
  --model sensenova-6.9-flash --base-url https://token.sensenova.cn --claude-base-url http://127.0.0.1:18999 \
  --protocol anthropic --think-budget 8000 --context-tokens 200000 --max-out 16384 --model-tier auto \
  --max-iterations 60 --prices 1,0.1,4 --order-seed 0 --out benchmarks/results/2027-01-02-g13-ab
```

## 15. Non-ceiling batch widened — `k20_multi_api_project` + `b15_asset_kit` (2027-01-02)

Follow-up to §14: the pass-rate split there came from a single task, so the two remaining multi-step M2 tasks were run under the identical protocol (same model/budgets/prices/shim/`--order-seed 0`; k20 timeout 900 s, b15 600 s, `--max-iterations 60`). Raw results: `benchmarks/results/2027-01-02-non-ceiling-ab/`.

| Task | Agora | Claude Code | Note |
|---|---|---|---|
| `k20_multi_api_project` × s1,s2,s3 | 3/3 (86.6–100.4 s) | 3/3 (150.0–227.1 s) | both arms solve the multi-file/migrations/auth/pagination stack |
| `b15_asset_kit` × s1,s2,s3 | 3/3 (42.4–66.5 s) | 3/3 (49.3–120.6 s) | both arms solve the asset-kit/GLB contract |

Aggregate over the 6 pairs: both pass 6, only-Agora 0, only-Claude 0 — **k20 and b15 are at ceiling for this model in both arms**. Efficiency still separates them: Agora mean wall 74.9 s vs 136.5 s (1.8× faster; faster in 5 of 6 pairs) and ¥0.069 vs ¥0.3756 per passing task (≈5.4× cheaper).

**Combined non-ceiling standing (3 tasks × 3 seeds per arm, 9 pairs):** Agora 9/9 pass vs Claude Code 8/9, pair-splits only-Agora 1 (g13 seed 1) / only-Claude 0; Wilson 9/9 = 70.1%–100% vs 8/9 = 56.5%–98.0% — intervals still overlap, so this remains **supporting evidence, not statistical proof**. The honest reading: on the hardest tasks in the arena Agora does not lose a single pair across 9 paired runs, wins the only pair that split, and is 1.8–3.2× faster and ≈5–6× cheaper per pass throughout. Widening further needs either harder variants of k20/b15 or new non-ceiling tasks (more seeds of the same ceiling tasks add little information).

## 16. `g13` seeds 4,5,6 — doubling the non-ceiling sample (2027-01-02)

§14's pass-rate split rested on 3 seeds, so `g13_game_loop` was extended to seeds 4,5,6 under the identical protocol (`benchmarks/ab_compare.py`, shim, same model/budgets/prices, `--order-seed 0`). Raw results: `benchmarks/results/2027-01-02-g13-ab-seeds456/`.

| Seed | Agora | Claude Code |
|---:|---|---|
| 4 | PASS 163.2 s / 26 tools / ¥0.152 | PASS 409.2 s / 19 tools / ¥0.478 |
| 5 | PASS 140.9 s / 17 tools / ¥0.165 | PASS 342.1 s / 22 tools / ¥0.672 |
| 6 | PASS 211.5 s / 24 tools / ¥0.158 | PASS-at-wall **timed out at 900 s** (53 tools; usage n/a, not a clean finish) |

Batch aggregate: Agora 3/3 clean, mean wall 171.9 s, ¥0.1583/pass; Claude 3/3 oracle (2 clean), mean wall 550.4 s, ¥0.5604/pass over the 2 clean runs.

**Combined `g13` standing over 6 seeds per arm:** Agora **6/6, all clean**, mean wall 180.6 s, ≈¥0.154/pass; Claude Code 6/6 oracle but only 4/6 clean finishes (seed 3 and seed 6 both hit the 900 s wall), mean wall 579.8 s, ≈¥0.698/pass over clean runs — 3.2× slower, ≈4.5× cheaper for Agora. The pair-level split stays at **only-Agora 1 / only-Claude 0** (seed 1: Claude "success" with no game-over immunity).

**Honest bottom line.** Doubling the sample did **not** strengthen pass-rate significance: 12/12 vs 11/12 over the three non-ceiling tasks is Fisher p = 1.0, and the Wilson intervals still overlap. What the extra seeds did sharpen is the *reliability* asymmetry — across 12 paired runs Agora never approached a wall, while 2 of Claude Code's 6 `g13` sessions were killed at the 900 s cap (one of which the oracle still accepted). The measured claim remains: on non-ceiling tasks Agora is 1.8–3.2× faster and ≈4.5–6× cheaper per pass with no observed pass-rate disadvantage. Pass-rate superiority is still only *supported* (one pair-split in 12), not proven; tightening it requires harder task variants, not more seeds of the same task.

## 17. Live compaction + cross-session recovery on a multi-step task (2027-01-02)

ROADMAP M2 shipped the compaction and `--resume` machinery but had never exercised either on a 20–60 minute-horizon task with the oracle in the loop. Script: `benchmarks/compaction_recovery.py` (Agora arm only — Claude Code's compaction threshold cannot be pinned to the same budget, so this is not a paired A/B); raw results: `benchmarks/results/2027-01-02-compaction-recovery/` (`SUMMARY.md`, `records.json`). Protocol otherwise identical to §15; baseline is the full-context Agora arm of §15 (`--context-tokens 200000`, compactions=0).

**Phase A — live compaction.** `k20_multi_api_project` × seeds 1,2,3 with `--context-tokens 32000`: the kernel compacted 1, 1 and 2 times mid-task and still passed the oracle **3/3** (walls 98.3 / 86.4 / 118.2 s vs baseline 100.4 / 86.6 / 97.6 s — +6.4% mean wall; cost ¥0.0971 vs ¥0.0847 mean — +14.6%). Calibration note: 24,000 tokens was too tight and produced thrashing (59 Reads, hit the 900 s wall without finishing); 32,000 lands in the "compact late, compact rarely" regime the reserve logic intends.

**Phase B — cross-session recovery.** Same task, each run killed at 45 s (about half of a normal wall), then resumed from `sessions/<id>.jsonl` with `--resume`: **3/3 oracle pass** (resume walls 52.7 / 94.2 / 109.3 s; total 97.7 / 139.2 / 154.3 s — +37% over an uninterrupted run; cost ¥0.0964–0.1184, +26% vs baseline). The task is recovered, not restarted from scratch.

**Honest bottom line.** Both mechanisms now have live evidence on a hard task: mid-task compaction preserves correctness at single-digit-percent wall overhead, and killing the agent mid-task loses the run, not the work. Single task, three seeds, Agora arm only, and Phase B's fixed 45 s kill means the interruption point varies by run — these are mechanism-verification numbers, not performance claims.

## 18. `b16` paired A/B: a lost task, its root cause, and the fix (2027-01-02)

§14–§16 left one honest gap: the harder variants authored for M2 (`k21`, `b16`) had never been probed or paired. Two probes settled `k21_signed_webhook_relay` first: **2/2 Agora probe failures** (all six webhook contracts returned 200; retry counter wrong; second attempt ran 1699.7 s) — the task is beyond `sensenova-6.9-flash` in the Agora arm, so it is retired from the pass-rate pool until a softened variant exists. `b16_stack_with_bore` probed 1/2 pre-pairing (one 49.7 s pass, then transform-not-applied failures), which made it the new non-ceiling measurement tool.

**Initial paired A/B (3 seeds, identical protocol to §15):** raw results `benchmarks/results/2027-01-02-b16-ab/`.

| Seed | Agora | Claude Code |
|---:|---|---|
| 1 | FAIL 385.8 s / 22 tools | PASS 357.2 s / 23 tools |
| 3 | FAIL 61.0 s / 6 tools | PASS 153.0 s / 12 tools |
| 2 | FAIL 174.3 s / 20 tools | PASS 192.9 s / 12 tools |

**Agora 1/3 vs Claude 3/3 — the first paired loss on record.** Root cause was not the model and not the new Windows platform layer: Agora's own Blender domain playbook said *"NEVER apply location … which inspectors check"* (added 2026-12-30), while the `b16` brief demands "all transforms fully applied" and its oracle rejects any non-identity `matrix_world`. Four of five Blender oracles (`b11`, `b12`, `b15`, `b16`) expect applied transforms; only `b14` wants live locations. The agent was following a wrong domain rule against a right brief; Claude Code, which has no such pack, obeyed the brief. The pre-fix old-vs-new control (same probes on a `c330338` worktree vs `7ca8591`: 2/3 vs 0/3, identical transform-not-applied failure signature) confirmed the platform layer is behavior-neutral on macOS — the same playbook bug loses runs on both versions.

**Fix.** Playbook rule 4 rewritten to be brief-dependent (identity via `transform_apply` when the brief says "fully applied"; live locations only when the brief explicitly places objects), plus a post-save `matrix_world` re-check instruction. Regression guard added to `tests/test_domains.py` (playbook must not take sides absolutely). Suite at 400, all green.

**Post-fix paired A/B (3 seeds, identical protocol):** raw results `benchmarks/results/2027-01-02-b16-ab-postfix/` (verification-only agora arm first: `2027-01-02-b16-ab-fixed-agora/`, 3/3).

| Seed | Agora | Claude Code |
|---:|---|---|
| 1 | PASS 143.2 s / 15 tools / ¥0.150 | PASS 153.7 s / 13 tools / ¥0.350 |
| 3 | PASS 149.3 s / 18 tools / ¥0.166 | PASS 349.0 s / 29 tools / ¥0.698 |
| 2 | PASS 170.2 s / 24 tools / ¥0.227 | PASS 224.3 s / 16 tools / ¥0.737 |

Batch aggregate: both arms **3/3 clean**; Agora mean wall 154.2 s vs 242.3 s (**1.57× faster, faster in 3/3 pairs**), ¥0.181 vs ¥0.595 per passing task (**≈3.3× cheaper**).

**Honest bottom line.** The b16 loss was real, diagnosed to a one-line domain-pack contradiction, and fixed with measured evidence: the same task went 1/3 → 3/3 under an identical protocol. Combined non-ceiling standing over four tasks × 3 seeds per arm (12 pairs): Agora **12/12 clean** vs Claude Code 12/12 oracle / 11/12 clean (only-Agora 1 pair split), Fisher p = 1.0 — pass-rate superiority remains *supported, not proven*; what changed is that the one task Agora was losing, it now wins cleanly, faster and ≈3.3× cheaper. `k21` needs a softened variant before it can sharpen the pool further.

## 19. `k22`: a softened `k21`, and an A/B that caught a spec ambiguity (2027-01-02)

§18 retired `k21_signed_webhook_relay` as beyond the model (2/2 probe failures). To keep a backend non-ceiling tool in the pool, `k22_basic_webhook_relay` softens it along the axes the probes failed on: no stale-ts rejection, no attempts cap / `failed` state, no mid-flight kill, no exact attempt counts. It keeps the real contracts — HMAC-SHA256 raw-body signature enforcement (403), replay protection without re-contacting downstream, pending/delivered relay with a background retry loop, persistence plus retry-resume across one restart, and the two-file split. Selftest: golden 2.7 s pass, seed fails. Agora probe: **pass in 134.3 s** — non-ceiling confirmed.

**A/B v1 (3 seeds, §15 protocol):** both arms 2/3 — and the split was perfectly balanced (seed 1 only-Claude, seed 3 only-Agora). Both single failures shared an identical signature: the app reached `delivered` with `attempts=1` after a failed first call, i.e. it did not increment `attempts` on the successful retry. Drilling in showed this was **our spec bug, not an agent bug**: the prompt only tied "increments attempts" to failure marking, while the oracle/golden counted every attempt. Claude Code and Agora read the same ambiguity the same way — a fair measurement tool must not hinge on unspecified semantics. Raw v1 kept at `benchmarks/results/2027-01-02-k22-ab/` as documentation of the trap.

**Spec clarified** ("every relay attempt, whether it succeeds or fails, increments attempts by exactly 1"), selftest re-verified, and A/B re-run:

**A/B v2 (3 seeds, identical protocol):** raw results `benchmarks/results/2027-01-02-k22-ab-v2/`.

| Seed | Agora | Claude Code |
|---:|---|---|
| 1 | PASS 107.4 s / 11 tools | PASS 272.5 s / 13 tools |
| 3 | PASS 184.1 s / 26 tools | PASS 306.6 s / 10 tools |
| 2 | PASS 143.2 s / 13 tools | PASS 163.5 s / 13 tools |

Batch aggregate: both arms **3/3 clean**; Agora mean wall 144.9 s vs 247.5 s (**1.71× faster, faster in 3/3 pairs**), ¥0.1162 vs ¥0.4239 per passing task (**≈3.6× cheaper**).

**Combined non-ceiling standing over five tasks × 3 seeds per arm (15 pairs):** Agora **15/15 clean** vs Claude Code 15/15 oracle / 14/15 clean, Fisher p = 1.0 — pass-rate superiority remains *supported, not proven*, and k22 shows why the search should continue: a balanced 2/3-vs-2/3 split task with a distinct per-pair failure pattern is exactly the kind of instrument that can eventually separate the arms if one scaffold reliably fails contracts the other handles.

## 20. Paired sign test: `g13` to 12 seeds — speed and cost separate, pass rate still does not (2027-01-02)

§19 left the pass-rate question open at 15/15 vs 14/15. The one task with a recurring asymmetry is `g13_game_loop` (Claude Code keeps leaning on the 900 s wall), so it was extended from 6 to 12 seeds in two batches (`results/2027-01-02-g13-ab-seeds789/`, `results/2027-01-02-g13-ab-seeds101112/`), and a proper paired instrument was added: `benchmarks/paired_sign_test.py` (14 unit tests; suite now 414) — it de-duplicates `ab_compare` records into same-seed pairs, scores oracle-pass and clean-finish (oracle pass without a wall lean), and runs exact sign tests over discordant pairs plus Fisher exact on pooled counts.

**`g13` at 12 seeds:** Agora 12/12 oracle pass, all clean; Claude Code 12/12 oracle pass but only **8/12 clean** (seeds 3, 6, 9 leaned on the 900 s wall at 900.0 s / 702.1 s / 579.1 s; seed 1 finished "successfully" without game-over immunity). Clean-finish Fisher p = 0.093 — suggestive, one batch short of the 0.05 line, and seeds 10–12 showed the Claude arm recovering (all clean), so the wall leans are partly environment-load variance rather than a stable scaffold property. Honest read: not yet a claim.

**Pooled non-ceiling standing over 5 tasks × up to 12 seeds = 24 same-seed pairs** (k20, b15, g13 × 12, b16, k22):

| Metric | Agora | Claude Code | Test | p |
|---|---|---|---|---:|
| Oracle pass | 24/24 | 23/24 | Fisher | 1.0 |
| Clean finish | 24/24 | 20/24 | Fisher / sign (4–0 discordant) | 0.109 / 0.125 |
| Wall clock | faster in **23/24** pairs | — | sign | **5.7e-06** |
| Cost | cheaper in **21/24** pairs (¥3.19 vs ¥14.48 total, 4.54×) | — | sign | **1.5e-03** |

**What changed statistically:** the *speed* and *cost* advantages are now formally significant under a paired design, not just large ratios — for the first time the goal's 迅速/省钱 dimensions rest on hypothesis tests rather than point estimates. The pass-rate dimension remains supported-not-proven (p = 1.0 on both metrics), and the clean-finish asymmetry (4–0 discordant, all in Agora's favor) is the thread worth pulling: one more instrument like `g13` with a stable contract-failure mode in one arm would give the discordant-pair mass needed for p < 0.05 on capability itself.

## 21. Harness overhead: the initial design's bet, measured and tightened (2027-01-02)

The initial design rests on four bets: a **minimal harness** (small fixed prompt, zero core dependencies, fast start), a **forge → selftest → regression → skill** pipeline that runs on the spot, **model-tier adaptivity** (`--model-tier auto`), and **endpoint-agnostic access** (local Ollama or any OpenAI-compatible API) with backend / Blender / Godot specialist packs. This section turns the runtime half of that bet into a reproducible offline measurement (`benchmarks/harness_perf.py`, no model calls; run with `PYTHONPATH=.` so file I/O stays on the fast path on this machine) and fixes the one real bottleneck the profile exposed.

**Fixed per-turn footprint** (`system + tool schemas`, `ceil(chars/4)`; tier × `--domain`):

| tier | default | backend | blender | game |
|---|---:|---:|---:|---:|
| `strong` (24 tools) | 3,827 | 4,444 | 4,600 | 4,436 |
| `medium` (17–18 tools) | 3,129 | 3,913 | 3,207 | 3,043 |
| `weak` (12–13 tools) | 2,366 | 3,187 | 2,822 | 2,658 |

Counts are active + deferred: the tier profiles move tools out of the schema and behind `ToolLoad` (strong 24/2, medium 17/9, weak 12/14 deferred), so the same agent ships ~2.4–3.8k fixed tokens depending on model strength — the ~7× advantage over Claude Code's 21.7k fixed tokens in §9 is a property of the tier mechanism, not of one lucky configuration.

**What the profile found.** `ToolRegistry.capability_map()` was re-reading and parsing every `v*.json` + `v*.py` from disk on each call — 2.17 ms with 14 tools — and it is consulted several times per task and on every regression replay. Three changes followed:

1. **`ToolRegistry` read cache** keyed on cheap stat fingerprints: each tool directory's mtime (versions added/removed by another process) plus the `(mtime, size)` of every cached version file (in-place rewrites never touch the parent's mtime). `capability_map()` 2.173 ms → 0.175 ms per call (**12.4×**); a 4-case `cycle()` 304 ms → 253 ms (**1.20×** — the remainder is the sandboxed replay itself, which is the product). Measured before/after with three alternating runs each on the same machine (`git stash` of the single file), medians quoted.
2. **Procedure-skill promotion no longer re-runs the regression suite.** A procedure skill is prompt text only: nothing executable changed since the suite ran at the top of the same cycle, so the second full replay could only reproduce the first result. The repair-promotion path now saves one full regression pass per round.
3. **Ollama autodetect prefers resident models.** `GET /api/ps` (1 ms) lists what is already in VRAM; candidates loaded in VRAM are tried before the static preference order, so the startup probe no longer pays a cold model load when a warm model exists (warm detect on this machine: 83–87 ms; cold load of a non-resident model can cost seconds).

**Startup.** `import agora.cli` takes 36–60 ms (median of 3, machine-load dependent) — the ~0.25 s to first request claim survives all of the above. Zero core dependencies remains true: every measurement runs on the standard library.

**Tests.** `tests/test_registry_cache.py` (10 tests) covers cache hits, list-copy semantics, add/remove invalidation, externally added version files, in-place edits, and the `/api/ps` preference (including non-Ollama endpoints); suite is now 424, all green.

**Honest bottom line.** The fixed-prompt advantage was already the design's core economics; this pass makes the forging pipeline pay less overhead for the same guarantees (12.4× cheaper lookups, 1.20× faster cycles) without weakening isolation, and it documents the footprint per tier × domain so the advantage can be tracked instead of asserted.

## 22. Extending the pass-rate sample: an aborted batch, host anomalies, hardened measurement (2027-01-02)

The one number left short of significance in §20 was clean finish (24/24 vs 20/24, sign 4–0 → p = 0.125): reaching 6–0 would clear p < 0.05 with the same instrument. The next step was therefore `g13_game_loop` seeds 13–20 (eight more same-seed pairs), announced before running. The batch was attempted three times and **aborted every time; none of its runs enter the pool** — because what failed was the measurement apparatus, not either arm:

1. **Host clock steps.** A probe ticking every 2 s in the background on this machine logged `time.time()` advancing 912.4 s while `time.monotonic()` advanced 2.0 s (idle-gap clock catch-up). One Claude arm measured `wall_s` 2002.5 s with `timed_out=False`: its 600 s API timeout and our 900 s deadline are monotonic, so both fired on time — only the wall-clock reading was inflated, and the arm was recording a genuine stall.
2. **Upstream mid-stream stalls.** The shim's handler thread was sampled twice stuck in `SSLSocket_read` for 20+ minutes with a partial response already sent; the Claude arm behind it waited until Claude Code's own "API Error: The operation timed out" (~600 s), and one job never produced any result rows at all.

A stall or clock step is a network/host fault, not a scaffold property; counting it for or against an arm would corrupt the paired test. So the seeds stay unmeasured, and the pre-registered 24-pair pool of §20 stands unchanged: **oracle pass 24/24 vs 23/24 (Fisher p = 1.0), clean finish 24/24 vs 20/24 (Fisher p = 0.109, sign 4–0 p = 0.125), wall faster in 23/24 pairs (p = 5.7e-06), cost cheaper in 21/24 (p = 1.5e-03)**. The pass-rate claim remains *supported, not proven*.

**Hardening shipped out of the incident** (so a future re-run is not lost to the same faults):

- `benchmarks/ab_compare.py::_run_capped` — one helper for all three arms: the child's output is drained on a daemon thread, the deadline and `wall_s` use `time.monotonic()`, and a missed deadline SIGKILLs the child's process group with a bounded grace before abandoning the reader. A hung gateway socket or an escaped grandchild can no longer wedge a batch, and a clock step can no longer inflate or shorten a measurement. `tests/test_multiseed_benchmark.py::CappedProcessTest` (3 tests) covers normal capture, a hanging child, and a closed-pipe grandchild.
- `benchmarks/anthropic_compat_shim.py` — logs a `phase: "start"` line when a request reaches upstream, and `--stall-timeout` (default 180 s, 150 s used here) bounds connect, headers and every mid-stream read, so a silent stream fails and is logged instead of hanging the client. `tests/test_shim_stall.py` (1 test) drives a deliberately stalling upstream through the proxy.
- Per-arm progress lines in the batch log (`arm X returned wall=… timed_out=…`) so a stuck arm is visible without sampling threads.
- Suite **428 tests** (3 skipped), all green.

**Next for this dimension:** the same seeds 13–20 run on a host whose clock does not step (or behind the new stall guard); the analysis is already scripted (`benchmarks/paired_sign_test.py`) and needs two more Agora-only clean pairs to cross p < 0.05 on the sign test.
