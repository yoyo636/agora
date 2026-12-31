# Reproducible benchmarks: Agora vs Claude Code on the same model

This directory contains the scripts, settings and raw sanitized JSON results behind the numbers in
[`docs/BENCHMARKS.md`](../docs/BENCHMARKS.md). **We publish wins and regressions alike**, and we never edit
oracle scores after a run.

## What is held equal

For every paired task:

| Setting | Both arms |
|---|---|
| Model ID | Identical (e.g. `sensenova-6.9-flash`) |
| Thinking budget (`budget_tokens`) | Identical (default `8000`) |
| Context window budget | Identical (`200000` tokens) |
| Requested max output tokens | Identical (`16384`) |
| Task prompt, seed workspace, hidden oracle, wall-clock timeout | Identical (`training/harness.py`) |
| Agent state | Fresh home directory + fresh workspace per run (no carried-over lessons) |

**Known residual differences (not hidden):**
- System prompt and tool schemas differ — that is the harness difference being tested.
- Claude Code does not expose a portable `--temperature` flag on all builds, so it uses endpoint default
  temperature. Agora uses its model-tier profile temperature (e.g. `0.15` for `medium`) unless `--temperature` is passed.
- When using a non-Anthropic Anthropic-compatible gateway, Claude Code emits `thinking.type=adaptive` and extra
  fields; `anthropic_compat_shim.py` rewrites `adaptive` to `enabled` + `budget_tokens` and strips unsupported
  fields so Claude Code and Agora hit the same upstream endpoint with the same thinking budget.
- The proxy/endpoint token accounting differs slightly (Claude Code's reported `usage.input_tokens` vs Agora's
  summed per-turn `input_tokens` + `cache_read_input_tokens`).

## Files

- `anthropic_compat_shim.py` — local HTTP/1.0 Anthropic Messages compatibility shim. No embedded keys.
  Listens on `127.0.0.1` only. Reads `x-think-budget` header (sent by `ab_compare.py` via
  `ANTHROPIC_CUSTOM_HEADERS`) or falls back to `--budget`.
- `ab_compare.py` — runs each task on Agora and Claude Code simultaneously (separate workspaces), evaluates
  both with the hidden `training/` oracle afterwards, and writes one JSON per task. Agora per-turn token
  usage is captured automatically via an in-process wrapper; Claude Code usage comes from its `result` event.
- `results/2026-12-30-baseline/` — baseline Agora (before model-tier profiles, plateau stop and extra tools)
  vs Claude Code `2.1.178`. Note: baseline collection script truncated Agora's `reason` string to its first
  word (`"model"` = `model finished`, `"iteration"` = iteration limit reached), and only recorded full Agora
  token usage on runs that used the fixed usage wrapper (`g02`).
- `results/2026-12-30-tier-profile/` — same 6 tasks, same model/budget, after adding model-tier profiles,
  extra deferred tools, domain verification recognition and plateau early-stop. **Unmodified pre-hotfix record**:
  this run still had the `ToolLoad` `by_name` omission and old Blender playbook rule 4 (see `docs/BENCHMARKS.md` section 4).
- `results/2026-12-30-toolload-hotfix/` — separate Agora-only verification probe on `b03` after fixing `ToolLoad`
  registration and Blender playbook rule 4. **Not an A/B pair** (Claude Code was not re-run for it).
- `summarize_results.py` — renders Markdown per-task tables and aggregates directly from any results
  directory (legacy single-run layout and the multi-seed `{"runs": [...]}` layout). For multi-seed runs it adds
  95% Wilson confidence intervals for the oracle pass rate, clean-finish rate, mean wall time, token totals,
  estimated total cost and **estimated cost per passing task**. Token prices come from
  `--prices input,cache_read,output` (CNY per million tokens) or from the run's `run_metadata.json`. Also
  supports `--json-out PATH` and `--format json` for machine-readable output.

## Prerequisites

1. Python 3.9+ (stdlib only for both benchmark scripts).
2. Claude Code installed and on `PATH` (`claude --version`). Tested with `2.1.178`.
3. Blender (for `b*` tasks) and Godot 4 (for `g*` tasks) on `PATH` — or run only backend tasks (`k*`).
4. Export an API key in the environment (never commit keys):
   ```bash
   export AGORA_LLM_API_KEY="sk-..."
   ```

## How to reproduce

1. Start the compatibility shim in terminal A (only needed if your upstream rejects Claude Code's default
   `thinking.type=adaptive`):

   ```bash
   python3 benchmarks/anthropic_compat_shim.py --port 18999 \
       --upstream https://token.sensenova.cn --budget 8000
   ```

2. Run the paired A/B in terminal B:

   ```bash
   export AGORA_LLM_API_KEY="sk-..."
   python3 benchmarks/ab_compare.py \
       --model sensenova-6.9-flash \
       --base-url https://token.sensenova.cn --protocol anthropic \
       --claude-base-url http://127.0.0.1:18999 \
       --think-budget 8000 --context-tokens 200000 --max-out 16384 \
       --model-tier auto \
       --tasks k01_idempotent_charges k02_atomic_transfers \
               b02_manifold_cup b03_material_render \
               g01_player_controller g02_asset_pipeline \
       --out benchmarks/results/my-own-run
   ```

   `--model-tier auto` uses automatic model classification (the default for `agora code`).
   Pass `--model-tier off` to disable tier profiles entirely and reproduce legacy kernel behavior.

3. Inspect the hidden oracle verdict (`oracle.ok` in each task JSON — the agent never sees this check),
   `wall_s`, `iterations` / `num_turns`, `n_tool_calls`, `usage` / `usage_sum` and `reason`.

## Multi-seed runs (n >= 3)

`ab_compare.py` defaults to `--seeds 1,2,3`. Every `(task, seed)` job runs in its own fresh workspace,
isolated `AGORA_HOME` and isolated Claude config dir; the job order is shuffled deterministically from
`--order-seed` so slow endpoint drift is not aligned with one task or arm, and both arms of a pair start
simultaneously. Results are written as `<task>.json = {"task": id, "runs": [{"seed": n, "agora": {...},
"claude": {...}}, ...]}`; `workdir` is stripped and any `sk-...` token is redacted before writing.
`run_metadata.json` records model, budgets, seeds, order seed, prices and the residual asymmetries.

```bash
python3 benchmarks/ab_compare.py \
    --model sensenova-6.9-flash \
    --base-url https://token.sensenova.cn --protocol anthropic \
    --claude-base-url http://127.0.0.1:18999 \
    --think-budget 8000 --context-tokens 200000 --max-out 16384 \
    --model-tier auto --seeds 1,2,3 --prices 1,0.1,4 \
    --tasks k01_idempotent_charges k02_atomic_transfers \
            b02_manifold_cup b03_material_render \
            g01_player_controller g02_asset_pipeline \
    --out benchmarks/results/2027-01-02-multiseed

# Regenerate the exact Markdown tables (and JSON) from saved results at any time:
python3 benchmarks/summarize_results.py benchmarks/results/2027-01-02-multiseed --json-out /tmp/summary.json
```

Useful flags:
- `--arms agora` / `--arms claude` — run a single arm (cheaper; useful for smoke tests before a full paired run).
- `--seeds 1,2,3` — number of independent runs per task (each seed is a fresh run, not a different prompt).
- `--order-seed N` — deterministic job shuffle seed (recorded in metadata for reproducibility).
- `--prices 1,0.1,4` — CNY per 1M tokens (`input,cache_read,output`); stored in metadata, never hardcoded.

The run also writes `summary.json` and `SUMMARY.md` into the output directory. `summarize_results.py` computes
the 95% Wilson score interval (`p +/- ...`) on the aggregate oracle pass rate, and `cost per passing task`
is `estimated total cost / number of oracle passes` (reported only when at least one run passed and at least one
run has usage). Paired outcomes per same-seed pair (both pass / only Agora / only Claude Code / neither) are
summarised so gains and regressions are visible side by side.

## Interpreting results honestly

- **n=1 is anecdotal.** A single run per task cannot prove statistical superiority, and upstream latency on
  non-Anthropic endpoints fluctuates substantially from run to run (we observed the same Claude Code task take
  87s in one run and 231s in another with identical settings).
- **Separate `oracle.ok` from clean finish.** An agent can leave the right code on disk (oracle passes) while
  failing to exit cleanly before timeout or iteration limit. Both columns are reported.
- **Token price != request count.** Check `cache_read_input_tokens` vs uncached `input_tokens`; cache-read
  tokens are typically billed at a fraction of input price (verify your provider's price sheet).
- To contribute a reproduction on your hardware or another model, run the command above and open an issue
  with the **Benchmark report** template (label `area:benchmark`).
