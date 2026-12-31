# Agora Public Roadmap

> **Honesty note:** Agora is maintained by one developer. This roadmap is a priority list, **not a promise of delivery dates** and not a claim that any item is already achieved. Completed items point to code or benchmark results; open items are tracked in [GitHub Issues](https://github.com/yoyo636/agora/issues).

## Current honest status (December 2026)

- What works today: a coding kernel (`agora code`) with native tool calling, session persistence, workspace snapshots/rollback, protected tests, context compaction, runtime tools (managed background processes, HTTP, read-only SQLite), domain tools for Blender and Godot, model-tier profiles (`strong`/`medium`/`weak`) with automatic model classification, a self-evolution loop (lesson mining, capitalised procedure skills), and an 11-task specialist arena with hidden oracles (`training/`).
- Known limits:
  - Community is essentially starting from zero (0 external contributors, 0 stars at project baseline).
  - Benchmark sample sizes are tiny (single-digit tasks per domain, mostly n=1 runs), so single-run numbers cannot prove statistical superiority.
  - Model quality is still the dominant factor on hard coding tasks; specialised harness tools mainly help on verification loops and cost discipline.

## Milestone 1 — Harness convergence & cost discipline (in progress)

Goal: **beat or match Claude Code with the exact same model, thinking budget, context window and price**, measured on reproducible tasks.

- [x] Native Anthropic Messages protocol client (`--protocol anthropic --think-budget`) so Claude Code and Agora can share a non-Anthropic endpoint with identical thinking budget.
- [x] Compact extra tools (`MultiEdit`, `TestRun`, `SyntaxCheck`, `HttpBatch`, `GitDiff`, `WebFetch`, `JsonQuery`, `FindSymbol`, `ImageStats`) behind a tier-aware active/deferred split (`ToolLoad`).
- [x] Three model profiles (`strong` / `medium` / `weak`) + `--model-tier auto` detection and optional `--probe-model` micro-probe (`agora model-tier` to inspect).
- [x] Domain verification tools (`BlenderRun/Inspect/Render`, `GodotRun/Check`) count for `_verification_gap`, and kernel stops cleanly after a verification plateau instead of burning 60 rounds.
- [x] Domain evidence gate for the backend pack: after the last edit `HttpRequest` / `HttpBatch` / `SqliteQuery` / `TestRun` must succeed for `--domain backend`; a plain `Bash` exit 0 (syntax check) no longer satisfies the contract (found during recipe live runs — the first run was reported `verified` after `py_compile` only; the next run proved the fix with `HttpBatch` + `SqliteQuery` read-backs). Extended the same gate to the other two packs: `--domain blender` requires `BlenderInspect` / `BlenderRender` / `BlenderRun` after the last edit, and `--domain game` requires `GodotCheck` / `GodotRun`; a syntax check no longer closes any of the three packs.
- [ ] Repeat paired runs on `k01–k04`, `b01–b05`, `g01–g02` with **n ≥ 3 seeds** and report pass@1 mean, Wilson 95% confidence intervals, and cost per passing task. ([#6](https://github.com/yoyo636/agora/issues/6)) — **partial (2026-12-31, extended 2027-01-01):** 6 of 30 tasks measured (`k01`, `b02`, `g02` × seeds 1,2,3 = 9 paired runs per arm): both arms 9/9 oracle pass, Agora ~6.2× lower estimated cost and ~2× faster overall (Claude faster on `g02`); raw results in `benchmarks/results/2026-12-31-multiseed/`, write-up in `docs/BENCHMARKS.md` §8. Complementary zero-cost measurement (§9, `benchmarks/prompt_footprint.py`): fixed per-turn input overhead is ≈2,976 tokens (system+tools, 17 tools, 12.4 KB first request) for Agora vs ≈21,747 tokens (26 tools, 93.5 KB) for Claude Code 2.1.178 — 7.3× smaller fixed input per turn, cacheable on both sides. Second batch (§10, `benchmarks/results/2027-01-01-multiseed-b2/`): `k02`, `k04`, `g01` × seeds 1,2,3 — both arms 9/9, Agora ¥0.7677 vs Claude Code ¥2.3651 (3.1× lower), mean wall 105.5 s vs 136.4 s (Claude faster on `k04`); combined 6 tasks / 18 pairs per arm: both 18/18, ¥1.2624 vs ¥5.4332 (4.3×). Remaining tasks: `k03`, `k09`, `k15`–`k19`, `b01`, `b03`–`b05`, `b10`–`b14`, `g03`, `g05`–`g07`, `g09`–`g12`.
- [x] Cost discipline: `--prices` / `--max-cost` token cost accounting and hard budget stop in the kernel, CLI and terminal UIs.
- [x] Prompt caching on Anthropic-protocol endpoints: ephemeral cache breakpoints on the system prompt, tool schemas and the rolling message tail (`AGORA_PROMPT_CACHE=0` to disable; a gateway that rejects the field triggers one automatic retry without markers). Measured on a compatible gateway: repeat request `input=3002 cache_read=2560` instead of 5562 uncached.
- [x] Vision feedback loop: let models that support image inputs directly inspect rendered PNGs inside the kernel tool loop. ([#7](https://github.com/yoyo636/agora/issues/7)) — implemented (`ViewImage` + `--vision auto|on|off`, tier-aware: strong/medium on, weak off; pure-stdlib PNG downscale; Anthropic `image` / OpenAI `image_url` blocks); live vision-vs-`ImageStats` benchmark note still pending.
- [x] Broaden `classify_model` heuristics for open-weight / MoE / gateway model IDs. ([#4](https://github.com/yoyo636/agora/issues/4)) — MoE `Nb-aMb` / `NxMb` parsing, token-boundary variant tags (fixes `gemini` read as `mini`), Kimi K2/K3, MiniMax M2, DeepSeek V3/V4, Gemini Pro, GPT-5 codex, o3/o4, Grok 4, GLM-4.5/4.6, QwQ, Qwen Coder.

## Milestone 2 — Arena depth & training signal

- [x] Expand the arena from 23 tasks to **30+ tasks** (10+ per domain), balanced across difficulty tiers, with CI `selftest` verifying seed fails / golden passes on every PR touching `training/`. Starter issues: backend #1, Blender #2, game #3. — **done (2027-01-01):** 30 tasks green (`selftest` 30/30). Backend 10/10 (`k01`–`k04`, `k09`, `k15`–`k19`); Blender 10/10 (`b01`–`b05`, `b10` live modifier stack, `b11` two-bone rig + skinned GLB, `b12` live Boolean bore, `b13` capped curve pipe, `b14` keyframed turntable); game 10/10 (`g01`–`g03`, `g05`–`g07`, `g09`, `g10` patrol/chase, `g11` stacking inventory, `g12` checkpoints + lives).
- [ ] Add multi-step project tasks (20–60 minute horizon: multi-file service with auth + pagination + migrations; multi-asset Blender scene; small Godot game loop) to test compaction and cross-session recovery.
- [x] Prove cross-session compounding: A/B "fresh home each run" vs "persistent home with mined lessons" on held-out tasks of the same task class, so we know whether learning actually transfers. ([#8](https://github.com/yoyo636/agora/issues/8)) — implemented (`benchmarks/learning_transfer.py`) and run once on 2026-12-31 (`benchmarks/results/2026-12-31-learning-ab/`): **null result on this held-out set** — control 9/9 and treatment 9/9 oracle pass, treatment ~16% more cost and ~15% slower; the mining phase produced only generic `repair_Bash` / `repair_Edit` procedures, so task-class-specific transfer remains open (see `docs/BENCHMARKS.md` §7).
- [ ] Follow-up on #8: mine task-class-specific procedures (not only generic `repair_*`), choose held-out tasks the model does not already solve at ceiling, and rerun the transfer A/B.

## Milestone 3 — Packaging, sandboxing & daily-driver ergonomics

- [ ] PyPI package release + Homebrew formula (currently `pip install` from source / release tarball). ([#9](https://github.com/yoyo636/agora/issues/9)) — **partial (2026-12-31):** Homebrew formula shipped in [`Formula/agora.rb`](Formula/agora.rb) and published to the [`yoyo636/homebrew-agora`](https://github.com/yoyo636/homebrew-agora) tap (`brew install yoyo636/agora/agora`; `brew audit --tap yoyo636/agora` clean, tap resolves to 0.2.1). On this host `brew fetch yoyo636/agora/agora` succeeds (sdist downloaded, sha256 matched) but `brew install` cannot complete because `sandbox-exec` itself is broken on macOS 27.3.1 (`/usr/bin/sandbox-exec -f /dev/null /bin/echo hi` fails, Homebrew's build step exits 71); the same build was replayed manually in a Homebrew `python@3.13` virtualenv from that sdist and `agora --help` ran. PyPI still needs the pending-publisher trusted-publishing entry from the account owner.
- [x] Optional container sandbox runner for untrusted model-generated commands. ([#10](https://github.com/yoyo636/agora/issues/10)) — `agora code --sandbox docker|podman` (`--sandbox-image`, `--sandbox-network`): Bash/TestRun run in a disposable container (`/work` mount, `--cap-drop=ALL`, `no-new-privileges`, pids/memory/cpu limits, `--user uid:gid`, `--network none` by default), fail-closed preflight before any model call, container removed on timeout, `ProcessStart` refused, 10 unit tests + live OrbStack/Docker 29.4 check; `SECURITY.md` describes the boundary and what stays host-side.
- [x] CI matrix runs training `selftest` + a tiny scripted smoke of `agora code` on every PR. ([#9](https://github.com/yoyo636/agora/issues/9)) — `.github/workflows/tests.yml`: `tests` on Python 3.9/3.11/3.13 plus an offline `arena-smoke` job (`training.harness selftest --domain backend`, `tests/smoke_code_cli.py` against a local fake endpoint, no network, no keys).

## Milestone 4 — Open, healthy community (no fake growth targets)

We measure community health by **real contributors and reproducible external runs**, never vanity metrics:

- [x] Open governance files: MIT LICENSE, CONTRIBUTING, CODE_OF_CONDUCT, SECURITY policy, issue/PR templates, GitHub Discussions enabled (welcome thread: https://github.com/yoyo636/agora/discussions/11).
- [x] Public, honest benchmark results (wins *and* losses included) under `benchmarks/` and `docs/BENCHMARKS.md`.
- [ ] First **external contributor** PR merged (not from the maintainer account).
- [ ] Benchmark reproduction by someone running `benchmarks/ab_compare.py` on their own hardware/model and filing a `benchmark` report.
- [x] A small set of curated recipes (`docs/recipes/`) for common workflows (Blender asset pipeline, FastAPI/stdlib service hardening, local Ollama model setup). ([#5](https://github.com/yoyo636/agora/issues/5)) — `docs/recipes/`: index + `local-ollama-model-tiers.md`, `backend-hardening.md`, `blender-asset-pipeline.md`; all three were executed live on 2026-12-31 (Ollama `qwen2.5:3b`; backend + Blender with `sensenova-6.9-flash`), with measured results and the starter's reproduced race/double-charge recorded in each file.

## Non-goals (at least for now)

- Building a proprietary cloud IDE or a paid hosted control plane.
- Replacing general LLMs with our own foundation model.
- Inflating feature lists with unverified integrations or fake agent personas posting in the community.
