<p align="center">
  <a href="https://yoyo636.github.io/agora/"><img src="assets/agora-logo.svg" alt="agora — Ἀγορά τοῦ Λόγου · Assembly of Logos" width="720"></a>
</p>

<h1 align="center">Agora</h1>

<p align="center"><i>Ἀγορά τοῦ Λόγου</i> · <span>Assembly of Logos</span></p>

<p align="center">
  <a href="https://github.com/yoyo636/agora/actions/workflows/tests.yml"><img src="https://github.com/yoyo636/agora/actions/workflows/tests.yml/badge.svg" alt="tests"></a>
  <a href="https://github.com/yoyo636/agora/releases"><img src="https://img.shields.io/github/v/release/yoyo636/agora?color=b3432e" alt="release"></a>
  <a href="LICENSE"><img src="https://img.shields.io/badge/license-MIT-1b1310" alt="license"></a>
  <img src="https://img.shields.io/badge/python-3.9%2B-3a6ea5" alt="python">
  <a href="https://github.com/yoyo636/agora/stargazers"><img src="https://img.shields.io/github/stars/yoyo636/agora?style=social" alt="stars"></a>
</p>

<p align="center">
  <b>English</b> · <a href="README.zh-CN.md">简体中文</a> · <a href="https://yoyo636.github.io/agora/">Website</a> · <a href="docs/BENCHMARKS.md">Benchmarks</a> · <a href="https://github.com/yoyo636/agora/discussions">Discussions</a>
</p>

**Agora is an MIT-licensed terminal coding agent** (Python 3.9+, zero core dependencies) that **forges new tools when it lacks one**, tests them into reusable skills, and **adapts its tool schemas and loop discipline to model capability** (`--model-tier auto`). Works with local Ollama and OpenAI-compatible endpoints, with specialist support for backend code, Blender and Godot.

```bash
uv tool install "git+https://github.com/yoyo636/agora"   # or: pipx install "git+https://github.com/yoyo636/agora"
```

![Agora terminal demo](assets/demo.gif)

### Same-model A/B vs Claude Code `2.1.178` (directional, n=1 per task)

Same model (`sensenova-6.9-flash`), thinking budget (`8000`), context (`200k`), max output (`16384`), fresh workspaces and hidden oracle. Wins and losses are both published in [docs/BENCHMARKS.md](docs/BENCHMARKS.md).

| Metric | Agora (baseline) | Agora (`--model-tier`) | Claude Code |
|---|---|---|---|
| Clean finish (verified, no cap/timeout) | 5/6 | **6/6** | 6/6 |
| Tool calls (6 tasks) | 236 | 79 | 76 |
| Sum of task runtimes | 1321.1s | **748.7s** | 1616.4s |
| Hidden oracle pass | 6/6 | 5/6* | 6/6 |
| Est. token cost (¥1 / ¥0.1 / ¥4 per M) | — | **¥0.474** | ¥2.654 |

\* Pre-playbook-fix `b03` moved object origin into mesh vertices; after fixing the Blender playbook `b03` passed in 88.4s / 9 rounds ([details](docs/BENCHMARKS.md)). Cost uses list prices on a gateway where Claude's `cache_read_input_tokens` was 0 — treat ¥ as an order-of-magnitude comparison on this endpoint, not a universal ratio. **n=1 per task: directional evidence, not statistical proof.**

**Multi-seed paired statistics (2027-01-02, 24 same-seed pairs over 5 non-ceiling tasks).** Beyond the n=1 table above, the repository carries a paired instrument (`benchmarks/paired_sign_test.py`) and 24 same-seed pairs (`k20`, `b15`, `g13` ×12, `b16`, `k22`) scored with exact sign tests: oracle pass 24/24 vs 23/24 (Fisher p = 1.0), clean finish 24/24 vs 20/24 (p = 0.109), **wall clock faster in 23/24 pairs (sign p = 5.7e-06)**, **cost cheaper in 21/24 pairs (sign p = 1.5e-03; ¥3.19 vs ¥14.48 total, 4.54×)** — speed and cost are statistically significant; pass-rate superiority remains supported, not proven ([§20](docs/BENCHMARKS.md)).

**Harness overhead (offline, `benchmarks/harness_perf.py`, [§21](docs/BENCHMARKS.md)).** Fixed per-turn footprint (system + tool schemas) is 3.1k tokens at the default `medium` tier, and 2.4–3.8k across every tier × domain combination; the tier system mounts 24/2 (strong), 17/9 (medium), 12/14 (weak) tools active/deferred. `import agora.cli` takes 36–60 ms. The 2027-01-02 pass also made the forge pipeline pay less for the same guarantees: `ToolRegistry` lookups 2.17 ms → 0.18 ms (12.4×), a 4-case capitalization cycle 304 ms → 253 ms (1.20×), and Ollama autodetect prefers already-resident models.

If Agora is useful or interesting to you, a ⭐ helps other developers find it — and honest benchmark reports are very welcome via the [Benchmark report template](https://github.com/yoyo636/agora/issues/new?template=benchmark.yml).

An agent whose capabilities compound — and that grows into a community.

**Thesis: capability is not set at the factory.**

Most agents compete on *connecting more* — more channels, more integrations, more apps. Agora's axis is *generating more*: when it meets something it has never done, it forges a tool for it; a forged tool has to pass self-tests and a regression suite before it may go on duty; every round deposits its result as an asset, reused assets generate capital, and after a few rounds it is far stronger than it was out of the box.

## What's inside

**A loop** (`core/loop.py`)

```
observe -> think -> act -> read-back verify -> continue / stop
```

- Look before moving: read files, check memory, list capabilities, review what was just done.
- Never trust an action report: after a file edit **read it back and compare**; after a query **check that the result is not empty**.
- Every stop has a reason: verified / needs a human / out of steps / same action repeated (no progress).
- An empty result is not success, and "reported success but changed nothing" is not success either.

**A pair of hands** (`core/systemtools.py`, built in)

`fs.read` `fs.write` `fs.edit` `fs.list` `fs.search` `fs.exists` `fs.move` `fs.delete`
`shell.run` `git.run`

Every hand declares what it does to the world: `read` only observes, `write` changes files, `destructive` deletes or runs arbitrary commands.
**Default grants cover only the first two levels**; destructive actions need an explicit grant carrying `destructive`, otherwise they are blocked and reported in your briefing.
Every write leaves a path and before/after hashes, so "what exactly did it change?" always has an answer.

**A skill library that grows** (the capitalization loop)

Domain capabilities (CSV aggregation, log analysis, JSON query, ...) are not shipped in the box. They are forged on the spot when a gap appears, and only promoted to reusable assets after passing self-tests and the regression suite.

## The coding kernel (`agora code`)

The Claude Code–shaped half: the model decides, the kernel executes, feeds results back into the model's context verbatim, and keeps going until the job is actually done.

**Tools** (`core/devtools.py`, same contract as Claude Code)

`Read` (with line numbers, supports offset/limit) `Write` `Edit` (old string must be unique; ambiguity returns the current content; also supports line-number whole-line replacement) `Glob` `Grep`
`Bash` (runs in the project directory; destructive commands need a Talos seal) `TodoWrite` `Forge` (forge a new tool mid-session) `Talos` (petition the assembly)

**Extended catalog (more tools, without schema bloat)** (`core/extratools.py`, `core/modeltuning.py`)
On top of the base tools, runtime tools (`ProcessStart`, `HttpRequest`, `SqliteQuery`, ...) and domain tools, the catalog adds **10 compact tools**:
`MultiEdit` (atomic multi-replacement, all-or-nothing write) `TestRun` (project test command + concise `PASS`/`FAIL [exit N]` summary)
`SyntaxCheck` (`ast.parse` / `node --check`) `HttpBatch` (concurrent requests with status histogram) `GitDiff` (status/diff/staged/stat/log)
`WebFetch` (HTML stripped to plain text) `JsonQuery` (dot-path lookup into JSON files) `FindSymbol` (regex symbol-definition search) `ImageStats` (pure-stdlib PNG stats, channel coverage and bbox)
`ViewImage` (attach a PNG/JPEG/WebP render to the next model message so vision-capable models can look at it directly; auto-downscales large PNGs in pure stdlib, disabled on `weak` and with `--vision off`).

They are **not all mounted at once**. Model-tier profiles mount a tier-specific subset and expose the rest via `ToolLoad`; if the model calls a deferred tool directly, the kernel auto-loads it and executes it in the same turn (never a "tool not found" error).

**What the kernel does** (`core/kernel.py`)

- **Native tool calling**: the model emits tool calls directly; no JSON for us to parse out of prose.
- **Standard tool-result write-back**: every call gets a `role:"tool"` message (1:1, carrying `tool_call_id`); full output enters the context.
- **Workspace tour**: the top-level file listing is written into the system prompt at start, sparing small models the path guessing.
- **Read before edit**: `Edit` on an unread file is refused; a missing `old_string` returns the current content directly.
- **Anti-cheating**: when the task is "make the tests pass", rewriting test files is refused.
- **Nudging**: talk without action, no edits, edits without a re-run, previous command failed — the kernel feeds the failing output snippet back and asks it to continue (tier-dependent cap: 2 for `strong`, 4 for `medium`, 6 for `weak`; legacy default when profiles are off is 5).
- **Per-turn dedup and cap**: identical calls in one turn run once; at most 8 calls per turn.
- **Read-only parallelism**: consecutive batches of `Read`/`Glob`/`Grep` run concurrently on a `ThreadPoolExecutor`; writes and `Bash` stay serial; results are written back in original call order; `--no-parallel` disables it.
- **Completion needs verification evidence**: after a successful change (`Edit`/`Write`/`MultiEdit`), a verification check must have run *after* the last change and passed (`Bash` exit 0, `TestRun`, or domain tools `BlenderRun`/`BlenderInspect`/`BlenderRender`/`GodotRun`/`GodotCheck`). Once changes are verified, the kernel stops cleanly instead of burning rounds on endless extra checks: after `plateau_grace` rounds of checks with no new edits it finishes with a summary (`reason="verified (stopped after verification plateau)"`), and if changes are already verified when the iteration cap is reached it still records `ok=True` (so no spurious `task.failed` lesson is mined).
- **Failures enter the friction ledger -> gilding -> lesson reuse**: tool failures (including non-zero `Bash` exits) write `tool.failed` (`capability=repair.<Tool>`); a session that fails verification writes `task.failed`. For `repair.*` gaps, `cycle()` no longer forces a code tool but promotes, through the regression gate, a `kind="procedure"` lesson skill and registers it as a capital asset. The next kernel session injects that lesson automatically, writes a `skill.reused` event at the end and records reuse via `capital.record_use`.
- **Context compaction**: when over budget, old rounds are compacted into a working summary while the task statement is preserved.
- **Sessions on disk**: every round is written to `sessions/<id>.jsonl`.
- **Lessons**: coding mistakes are also distilled by `lessons.py` into procedure skills, auto-injected into the next session's system prompt (the kernel backfills lessons even when used standalone).
- **Proven capabilities are directly callable**: capabilities forged by the agent or installed from the community are registered as callable tools at init; their success/failure inside the kernel writes `tool.ok`/`tool.failed` and enters the capital book.

**Daily-driver reliability** (`core/chat.py` / `core/kernel.py` / `core/checkpoint.py`)

- **Native large-context channel for local Ollama**: `/v1/chat/completions` ignores `num_ctx` and silently truncates the left side (system rules and early tool results) at 4096 tokens; local Ollama switches automatically to native `/api/chat` with `num_ctx=16384` (`--num-ctx` or `AGORA_LLM_NUM_CTX` to tune). `ollama ps` confirms CONTEXT becomes 16384.
- **Network retries and graceful shutdown**: exponential backoff on HTTP 408/409/425/429/5xx and connection timeouts (default 3 retries; `ChatError.retryable` separates retryable from fatal 401/404); when retries run out or the model errors, the kernel does not dump a traceback — it returns `ok=False`, writes `kernel.error`/`kernel.done` and saves progress.
- **Token-budget truncation guard**: tokens are estimated from CJK/Latin ratios, the compaction threshold reserves room for output and tool schemas, and `max_tokens` is lowered per request so "input + output" stays within the window.
- **Protocol-safe compaction**: cut points never split an `assistant.tool_calls` message from its `role:"tool"` replies; when there are no old rounds to compact, oversized tool outputs are folded in the middle keeping head and tail, so a single huge file dump cannot burst the context.
- **Complete session persistence and resume**: every real message (including full `tool` output and tool_call) is written immediately to `sessions/<id>.jsonl`; `--resume <session_id>` restores the context (auto-filling dangling `tool_calls` left by an interruption before continuing); Ctrl-C exits cleanly with code `130`.
- **Workspace snapshot and one-command rollback**: `agora code` snapshots project sources to `<home>/checkpoints/<session_id>/` before running (skipping `.git`, virtualenvs, build dirs and large binaries). Whether changes come from `Edit`/`Write` or `Bash` (modify/delete/create files), `agora rollback <session_id>` restores and removes them precisely; a missing manifest refuses to touch any file; `--no-snapshot` disables it.
- **Optional container sandbox** (`--sandbox docker|podman`): wraps every `Bash` (and `TestRun`) command in a disposable container — workspace mounted at `/work`, `--cap-drop=ALL`, `no-new-privileges`, pids/memory/cpu limits, `--user <uid>:<gid>`, `--network none` unless `--sandbox-network`; the container is removed after each command and on timeout. A missing runtime or unreachable daemon **fails closed** (exit 2 before any model call) and never falls back to host execution; `ProcessStart` is refused in sandbox mode. Default image `python:3.12-slim` (`--sandbox-image` for your toolchain). Verified live on Docker 29.4: workspace writes persisted, network unreachable, `CapEff 0000000000000000`, container gone after timeout. See `SECURITY.md` for what stays host-side.
- **Model preflight**: the server's `/models` list is checked before running; a typo'd model name exits immediately (code 2) with the available models listed; a 404 caused by a stale manifest exits cleanly as `llm_error` on the first round.
- **Argument and edit guardrails**: invalid JSON tool arguments are not executed and return a correction hint; `Edit` line replacement echoes the surrounding lines and new total line count, preventing drift across consecutive line-number edits.
- **Cross-round repeated-failure fuse**: after the same `(tool, args)` fails twice consecutively in a session, the third attempt is intercepted with a "change approach" hint, breaking the loop where small models grind the same bad arguments for dozens of rounds.
- **Live progress and isolated post-processing**: `--verbose` prints each tool step immediately as it completes (`flush=True`), and network retries show backoff progress on stderr; post-session lesson mining, gilding and `--share` are fully exception-isolated — a post-processing error only prints a warning and never swallows the main result or rollback command.

**Usage**

```bash
# Defaults to local ollama (qwen2.5:3b); override with AGORA_LLM_*
agora --home ~/.agora code "There are failing tests in this project. Locate and fix them so the suite passes." --cwd ~/myproj --verbose

# Pick a model; Forge can use another; --share offers tools forged this session to the community market
agora --home ~/.agora code "..." --cwd . --model qwen2.5:3b --forge-model qwen2.5:3b --share

# Share a market across --home dirs: two agents using the same AGORA_COMMUNITY_HOME
AGORA_COMMUNITY_HOME=/tmp/agora-market agora --home /tmp/a1 code "..." --share --model qwen2.5:3b
AGORA_COMMUNITY_HOME=/tmp/agora-market agora --home /tmp/a2 community install --skill skill_cap_xxx
AGORA_COMMUNITY_HOME=/tmp/agora-market agora --home /tmp/a2 code "..." --model qwen2.5:3b

# Resuming an interrupted session, rolling back a session's workspace changes, setting the context window
agora --home ~/.agora code "finish what we started" --cwd . --model qwen2.5:3b --resume <session_id>
agora --home ~/.agora rollback <session_id> --cwd .
agora --home ~/.agora code "..." --cwd . --num-ctx 32768

# Before pointing it at a new machine: Python, home, model tier, credentials, optional binaries and an endpoint probe
agora --home ~/.agora doctor --model qwen2.5:3b --probe

# Untrusted model or prompt-injected task: Bash runs inside a disposable container (fails closed if Docker/Podman is unavailable)
agora --home ~/.agora code "fix the failing tests" --cwd ~/myproj --sandbox docker --sandbox-image python:3.12-slim

# Benchmarks: throwaway project with a real failing test; reports whether it ran tests, read code, fixed it, re-ran
python3 demo/code_benchmark.py --model qwen2.5:3b
python3 demo/code_benchmark.py --scripted   # offline deterministic version
```

(`python3 -m agora.cli` works anywhere `agora` does.)

`agora doctor` prints one `ok` / `warn` / `fail` line per check (never the key value) and exits non-zero only when an essential check fails; `--json` gives the same rows for scripts.

### Model-tier profiles (`--model-tier auto`, default on `agora code`)

`agora/core/modeltuning.py` classifies the model into `strong` (flagship coding models: Opus, Sonnet 5, GPT-5 Pro, DeepSeek R1, >=64B local models), `medium` (fast Flash / Haiku-class models: strong enough to code, prone to over-verifying) or `weak` (<=14B small local models or instruction-weak endpoints). You can inspect any classification offline with `agora model-tier <model> --domain backend`.

| Profile | When it fits | Temp | Max nudges | Plateau grace | Tool result cap | Backend domain: active / deferred tools (approx. schema tokens) |
|---|---|---|---|---|---|---|
| `strong` | Frontier coding models that rarely need hand-holding | 0.2 | 2 | 3 | 12,000 chars | 24 / 2 (only Forge, Talos deferred; ~3,633 tokens; vision on) |
| `medium` | Flash/Haiku/SenseNova 6.9 class; tight convergence contract + verification plateau stop | 0.15 | 4 | 2 | 8,000 chars | 18 / 8 (~2,895 tokens; vision on) |
| `weak` | 1B–14B small models; smallest tool surface + concrete step-by-step verification hint | 0.1 | 6 | 2 | 5,000 chars | 13 / 13 (~1,993 tokens; vision off) |

All three profiles carry a **stop contract** in the system prompt: ignore unrelated domain playbook entries (e.g. pagination/idempotency rules when the task didn't ask for them), and once a clean end-to-end verification passes, summarize and stop rather than inventing new load tests or cosmetic re-renders.

- `--model-tier auto|strong|medium|weak|off` — `auto` is default in the CLI; `--model-tier off` restores legacy kernel defaults (`model_tier=""` in `KernelConfig`, temperature 0.2, no deferred tool split). `--temperature` and `--max-iterations` explicitly passed by you always win over the profile.
- `--probe-model` — optional live micro-probe (two tiny no-tool prompts: strict JSON output + fixing `first([])`; thinking budget temporarily disabled). Score `< 50` downgrades one tier; result cached for 24h in `<home>/model_tiers.json`. `agora model-tier <model> --json` shows the active/deferred tool lists and approximate tool schema token count without making any API call.
- `--prices input,cache_read,output` / `--max-cost CNY` — cost discipline. `--prices` gives CNY per 1M tokens; `agora code` then accumulates token usage across turns and prints `usage: input=… cache_read=… output=… est_cost=¥…` at the end (also shown in the terminal UIs and `/status`). `--max-cost` is a hard ceiling: before starting any new tool work, the kernel stops with `reason=cost budget reached` once the estimate reaches it (requires `--prices`).
- `--vision auto|on|off` — image attachment for `ViewImage`. `auto` follows the profile (on for `strong`/`medium`, off for `weak`); `on`/`off` forces it. Images are sent as Anthropic `image` blocks or OpenAI `image_url` data URLs depending on `--protocol`; when vision is off, `ViewImage` returns an error and `ImageStats` stays the zero-cost default.

Usage examples:
```bash
agora model-tier sensenova-6.9-flash --domain backend --json
agora code "Fix the failing tests" --cwd . --model sensenova-6.9-flash --model-tier auto
agora code "Build a manifold cup" --cwd . --domain blender --model claude-sonnet-5   # classified strong


**Local 3B forging and sharing, measured** (`qwen2.5:3b`, shared `AGORA_COMMUNITY_HOME` market)

- `APICoder` is a forgiving contract: it accepts a Python code block directly (no more forcing 3B to escape multi-line source into JSON), auto-adds an `AGORA_RESULT` entry point (bringing its own `sys`/`json` imports), and retries up to 3 times with the AST error. `text.count_words` passes self-test and smoke in about 2.6 seconds.
- End to end: agent A calls `Forge` on round 1 to forge `cap_text_count_words` and calls it successfully in round 2 of the same session; after `share_tool` publishes it, agent B under another `--home` installs it via `install_capability` (`origin="community"`), it is exposed automatically inside the kernel, `qwen2.5:3b` calls it successfully, and `tool.ok` plus reuse are booked in agent B's ledger.

**Benchmark result** (throwaway project; `median` takes the wrong middle value for even lengths, 1 of 4 tests fails)

- Offline scripted: locate -> run tests -> read source -> fix -> re-run, `iterations=6 tool_calls=5`, `tests_pass_after=true`.
- Real local `qwen2.5:3b`: it locates tests, runs them, reads the source, but never grasps "average the two middle values for even lengths"; it tries to edit test assertions and invents `old_string`s, still wrong after 12 rounds. Every kernel guardrail (test protection, read-before-edit, nudging) fired as designed — the bottleneck is 3B's reasoning. Point the same kernel at a stronger OpenAI-compatible model and it works as-is.

## Quick start

**Install** (Python 3.9+; the core package has zero third-party dependencies):

```bash
# One command to get the `agora` command (recommended; add the full-screen TUI with "agora-agent[tui]")
uv tool install "git+https://github.com/yoyo636/agora"
# or
pipx install "git+https://github.com/yoyo636/agora"

agora --help
agora ui --plain        # line mode, no extra dependencies
agora status
```

**Platforms**: macOS/Linux and Windows are both supported. On Windows the
Bash tool prefers Git Bash (shipped with Git for Windows) and falls back to
cmd.exe; the system prompt tells the model which shell it gets and Python is
invoked as `python`. The full-screen TUI uses Textual (best in Windows
Terminal); `agora ui --plain` works everywhere. Key-file permissions
(`~/.agora`) rely on POSIX bits on macOS/Linux — on Windows treat the home
folder as user-private (no ACL hardening yet).

Homebrew users: the formula lives in [`Formula/agora.rb`](Formula/agora.rb) and is published from the tap repository [`yoyo636/homebrew-agora`](https://github.com/yoyo636/homebrew-agora) (pinned to the v0.2.1 release sdist with its sha256; it installs the core CLI, while the optional TUI extra stays a pip/uv concern):

```sh
brew install yoyo636/agora/agora
agora --help
```

`brew audit --tap yoyo636/agora` is clean; the sandbox here cannot complete `brew install`, so the install path was verified by building the same sdist in a `python@3.13` virtualenv and running the `agora` entry point.

Or skip installing and run straight from a clone (replace `agora` below with `python3 -m agora.cli`):

```bash
git clone https://github.com/yoyo636/agora.git
cd agora

# Six end-to-end demos + one acceptance run + one controlled experiment
python3 demo/loop_demo.py             # the loop: observe -> act -> read-back verify
python3 demo/hands_demo.py            # hands: read, edit, search, write; delete blocked, allowed after grant
python3 demo/capitalization_demo.py   # cold-start forge -> reuse -> capital promotion -> autonomous output
python3 demo/attention_demo.py        # agent identity, action receipts, dissuasion, decision briefing
python3 demo/community_demo.py        # two agents sharing one capability market
python3 demo/compounding_experiment.py # compounding controlled experiment (has a control group)
python3 demo/acceptance.py            # A1-A10 + community sharing acceptance, writes ACCEPTANCE.md

# Unit tests (424)
python3 -m unittest discover -s tests -v

# CLI
python3 -m agora.cli --home ~/.agora status
python3 -m agora.cli --home ~/.agora task "summarize sales by region in ~/Projects/agora/demo/sales.csv"
python3 -m agora.cli --home ~/.agora fs read <path>
python3 -m agora.cli --home ~/.agora fs edit <path> --old "old" --new "new"
python3 -m agora.cli --home ~/.agora fs search <pattern> --path .
python3 -m agora.cli --home ~/.agora fs write <path> --content "content"
python3 -m agora.cli --home ~/.agora grants add --scope "*" --destructive   # allow destructive actions
python3 -m agora.cli --home ~/.agora cycle        # run one capitalization cycle
python3 -m agora.cli --home ~/.agora autonomous   # capitalization + autonomous action
python3 -m agora.cli --home ~/.agora capital      # the capital book
python3 -m agora.cli --home ~/.agora identity     # agent identity and credentials
python3 -m agora.cli --home ~/.agora receipts verify
python3 -m agora.cli --home ~/.agora brief        # things that need your decision
python3 -m agora.cli --home ~/.agora respond <item_id> reject --note "not yet"
python3 -m agora.cli --home ~/.agora goals add --title "Weekly review" --milestone "summarize sales by region"
python3 -m agora.cli --home ~/.agora goals advance <goal_id>
python3 -m agora.cli --home ~/.agora community members
python3 -m agora.cli --home ~/.agora community health
python3 -m agora.cli --home ~/.agora channel poll --inbox in.jsonl --outbox out.jsonl
```

### Terminal interface (`agora ui`: full-screen TUI + line mode)

The interface runs only in a terminal — no browser, no GUI. Copy is **English + Greek-myth vocabulary** (type `/help` if a term is unfamiliar).

**Brand mark (Flame Signature · handwritten signature × forge gradient)**: the white calligraphic signature `agora` (SignPainter outlines converted to pure paths) sits on a diffuse "forge fire" gradient of rose, coral, amber and violet; below it the Greek tagline `Ἀγορά τοῦ Λόγου` and the English `ASSEMBLY OF LOGOS` are set in a high-contrast Didot-Bold with widened tracking and fully outlined — no dependency on system fonts. A single source of truth, `agora/ui/brand.py`, drives every rendering: the full-screen TUI HeroCard paints the 64×9 character grid cell by cell from the same flame colour field and overlays the white Unicode math-bold-script `𝓪 𝓰 𝓸 𝓻 𝓪` on its middle row, with the Greek tagline in italic gold and the English in marble; line mode emits the same banner through 24-bit ANSI backgrounds (falling back to a plain text-framed version without colour); vector assets are `assets/agora-signature.svg` (transparent, white) and `assets/agora-logo.svg` (1600×1000 flame field + signature + two-line tagline, centred at the top of this README).

**Launching** (both modes share the same kernel bridge and all slash commands; chosen automatically or specified explicitly):

```bash
# 1) Full-screen TUI (needs Textual and a real TTY; install "agora-agent[tui]" or use the repo .venv)
agora ui --cwd . --model qwen2.5:3b
# 2) Line mode (standard library only, no dependencies; used automatically for pipes/scripts/non-TTY)
agora ui --plain --cwd . --model qwen2.5:3b
# 3) Full launch guide, keys and command reference (without starting the UI)
agora ui --help
# Common options: --cwd --home --model --base-url --api-key --num-ctx --resume --no-snapshot --no-color
```

Selection rules: `--plain` forces line mode; `--tui` forces full-screen (a clear error and exit code 2 when Textual is missing or stdin is not a TTY); with no flag, a TTY with Textual runs the full-screen TUI, otherwise it falls back to line mode with a one-line reason on stderr. Credentials can come from `AGORA_LLM_BASE_URL` / `AGORA_LLM_API_KEY`.

**Full-screen TUI prompts, output and error feedback**
- A fixed multi-line composer at the bottom shows `Speak to the Oracle, Archon… (/ for commands, /help for myth terms)` with a gold `Ω` on the left; `Enter` sends, `Ctrl+J`/`Shift+Enter` inserts a newline, `/` opens inline command completion (`↑/↓` choose, `Tab` complete, `Enter` run), `Esc` interrupts a running turn, `Ctrl+C` interrupts when running or leaves at idle, `Ctrl+Q` quits.
- Output: a temple top bar (model + shortened project path), a live status bar (oracle stage phrases and spinner), a stream-rendered `Δελφικὴ Πυθία · DELPHIC ORACLE` reply, a collapsible `ThoughtBlock`, and clickable `ToolCard`s (`✓` laurel green success / `✗` terracotta failure; `Bash` counts as failed on non-zero exit).
- Errors: model retries show a gold-framed `Oracle storm — retry n/N`; model/tool errors show a red-framed panel; the turn ends with `✓ Verified` / `✗ Unverified` (with `reason` on the next line) / `◌ Interrupted`; an unknown slash command returns a red `Unknown command` panel pointing at `/help`.
- Talos seal modal: destructive commands pause the worker and raise a modal — `Y` seal once, `A` seal for the rest of the session, `N`/`Esc` refuse; the model/session pickers filter as you type and confirm with `Enter`.

**Line mode (`agora ui --plain`) prompts, output and error feedback**
- The startup banner prints the model, endpoint, project path (with snapshot state) and session id; the prompt is a gold `Ω › `.
- Inline events: `  consulting the oracle… (Ctrl+C interrupts)` -> streaming text -> `  → Tool  preview` -> `  ✓/✗ Tool  preview  0.02s  summary` (`Bash` shows `✗` on a non-zero exit); the result line reads `  ✓ Verified / ✗ Unverified / ◌ Interrupted  elapsed · turns · calls · Modified:N`, with a red `reason: ...` line when unverified, plus `session sess_xxx · /diff to inspect · /rollback to restore`.
- Errors use uniform panels `── Title ──` (`error` red, `gold` gold, plain bronze), e.g. `Models error`, `Resume failed`, `Rollback failed`, `Unknown command`; retries show `  ! Oracle storm — retry n/N`; interrupts show `  ! Hermes' caduceus raised — cancelling the running turn…`; leaving prints `Leaving the Agora. Session sess_xxx saved.` and `Resume with: agora ui --resume sess_xxx`.
- Menus: `/model` (numbered model list; type a number or model name, `Enter` cancels), `/resume` (numbered sessions with time and first prompt; number or session id), `/rollback` asks `[y/N]`, Talos asks `Seal? [y] once  [a] rest of session  [N] refuse › `; `Ctrl+C` interrupts the current turn, `Ctrl+D` or `/quit` exits.
- Event loop: a worker thread runs `kernel.run`, the main thread polls a queue and prints in real time; `permission` events are asked synchronously on the main thread and answered with `answer_permission` — everything is keyboard-only.

**Slash commands** (identical in both modes; type `/` to browse, `/help` for the manual and glossary): `/help`, `/model [name]`, `/models`, `/resume [id]`, `/sessions`, `/diff`, `/rollback [id]`, `/clear`, `/status`, `/tools`, `/skills`, `/capital`, `/gild` (点金 / gilding), `/touchstone [cmd]` (试金石 / touchstone), `/cancel`, `/quit`.

**UI/kernel decoupling**: `agora/ui/bridge.py` is pure Python with zero Textual dependency and drives the interface through read-only kernel callbacks (`on_delta`, `on_reasoning`, `on_tool_start`, `on_step`) and `cancel_event`; `agora/ui/launcher.py` owns mode selection and `--help`; kernel business logic is untouched (lesson text is all English so Chinese never leaks into the UI).

## Specialist training arena (Blender · 3D games · backend)

General agents stall in scripted 3D work and backend concurrency for the same reason: nothing measures the artefact. Agora ships three domain packs plus an open training ground:

- **Domain packs** (`agora/core/domains.py`): `agora code --domain blender|game|backend ...` injects a playbook and verification contract into the kernel prompt; `agora domains [blender]` prints one. Each pack also adds failure signatures that `LessonMiner` turns into procedure skills for the next session (12 domain rules, 30 in total). The pack is inferred automatically from the workspace (`project.godot`, a `build.py` with `import bpy`, a `.blend`) when `--domain` is omitted.
- **Domain tools** (`agora/core/domaintools.py`, `agora/core/runtime.py`): every session gets `ProcessStart` / `ProcessLogs` / `ProcessStop` / `ProcessList` (real background servers), `HttpRequest` (status + body, no curl parsing) and `SqliteQuery` (read-only unless `write=true`). `--domain blender` adds `BlenderRun`, `BlenderInspect` (re-opens `.blend`/`.glb` in a fresh headless Blender and reports measured sizes, topology, materials) and `BlenderRender` (Cycles render plus coverage, mean colour and dominant palette); `--domain game` adds `GodotRun` and `GodotCheck` (scene references, headless boot, first SCRIPT ERROR). The kernel also loads `AGENTS.md`/`CLAUDE.md` and detects the project's own test command before the first turn.
- **Arena** (`training/`): 30 tasks with deterministic hidden oracles that run outside the agent's workspace — 10 Blender (headless re-open + measure geometry, materials, render pixels, rigs/weights, Boolean bores, curve pipes, keyframed turntables), 10 backend (real HTTP server, concurrent clients, direct SQLite assertions) and 10 Godot 4 tasks (SceneTree input/physics simulation, GLB import + collider, pickups, pause menu, idle/walk animation, save/load, patrol/chase enemy, stacking inventory, checkpoints + lives). Every task carries a `golden/` solution, and `selftest` proves the starter state fails while the golden passes (30/30 green; Godot tasks verified on 4.8-stable).
- **Head-to-head runners**: `run --agent agora --model ...` versus `run --agent claude` on the same prompt, workspace, oracle and timeout; `learn --rounds N` reruns the arena against one persistent agent home so the lessons distilled from failures can be measured; results land as JSONL + Markdown in `training/results/`.

```bash
agora domains                                   # list packs
agora domains blender                           # print one playbook
python3 -m training.harness selftest            # seed fails, golden passes (30/30)
python3 training/harness.py run --agent scripted --domain backend
python3 training/harness.py learn --domain backend --rounds 3 --model <model>
```

Design, curriculum, fair-comparison protocol and roadmap: [docs/SPECIALIST_TRAINING.md](docs/SPECIALIST_TRAINING.md).

Step-by-step runnable walkthroughs for the three domain packs and local models: [docs/recipes/](docs/recipes/README.md) — [local Ollama + model tiers](docs/recipes/local-ollama-model-tiers.md), [backend service hardening](docs/recipes/backend-hardening.md), [Blender asset pipeline](docs/recipes/blender-asset-pipeline.md).

### Paired benchmark vs Claude Code (same model, same thinking budget)

We run paired A/B comparisons with the **exact same model (`sensenova-6.9-flash`), thinking budget (`8000`), context window (`200000`) and max output (`16384`)**, fresh workspaces/homes and the same hidden oracle, and publish both wins and losses (plus the raw sanitized JSONs) in [docs/BENCHMARKS.md](docs/BENCHMARKS.md). Reproduce them with [`benchmarks/ab_compare.py`](benchmarks/README.md). Baseline and after-optimization runs are **n=1 per task**, so treat them as directional evidence, not statistical proof. A 2026-12-31 three-way run on the same model also includes **Kimi Code CLI 2.10.0**: oracle pass Agora 6/6, Claude Code 5/6, Kimi Code 5/6 (clean finish 6/6, 5/6, 6/6; estimated ¥0.31 / ¥1.50 / ¥0.80) — see [docs/BENCHMARKS.md](docs/BENCHMARKS.md) section 5.

### External community (people, not agent-to-agent markets)

- **Roadmap and honest status**: [ROADMAP.md](ROADMAP.md) — individual-maintainer project, **0 external contributors** baseline, no fake growth targets and no promised dates.
- **Contribute**: [CONTRIBUTING.md](CONTRIBUTING.md), [CODE_OF_CONDUCT.md](CODE_OF_CONDUCT.md), [SECURITY.md](SECURITY.md) (private vulnerability reporting via GitHub Security Advisories).
- **Pick up work**: [good first issue](https://github.com/yoyo636/agora/issues?q=is%3Aissue+is%3Aopen+label%3A%22good+first+issue%22) (pinned starter tasks for backend, Blender and Godot arena suites, model-tier rules and workflow recipes).
- **Talk to maintainers**: [GitHub Discussions](https://github.com/yoyo636/agora/discussions) ([welcome thread](https://github.com/yoyo636/agora/discussions/11)). Benchmark reports use the [Benchmark report issue template](https://github.com/yoyo636/agora/issues/new?template=benchmark.yml).

Note: `AGORA_COMMUNITY_HOME` / `--share` above is the *agent capability market* (sharing forged tools between agents); the links in this subsection are the *open-source human community* on GitHub.

## How it gets stronger

One capitalization cycle, six steps:

```
Harvest friction  ->  Distill into a capability gap  ->  Forge a tool on the spot (with self-test)
     ->  Verify against the full regression suite  ->  Promote to a skill + record in the capital book + publish to community
     ->  Rollback (demote or retire if it regresses)
```

Two hard constraints:

- **Self-evolution without a verifier is self-sabotage.** A candidate that fails the regression suite is never promoted.
- **Capital comes only from reuse.** Asset value = reuse count × verified success rate; sitting on a shelf earns nothing.

## Measured: what multi-round capitalization actually buys

`demo/compounding_experiment.py` runs two groups of agents through the same stream of tasks, each wave introducing **a brand-new capability never forged before**; the non-capitalizing group empties its toolbox every wave (permanent cold start).

| Metric | Capitalizing group | Non-capitalizing group |
|---|---|---|
| Tasks completed | 13/13 | 13/13 |
| Forge attempts | **7** | 13 |
| Capabilities held at the end | **7 kinds** | 4 kinds |
| Final capital | **63.00** | 0.00 |
| Final exam (forging disabled) | **8/8 (100%)** | 5/8 (62%) |

The last row is the point: **when forging is no longer allowed, the capitalizing agent still owns all of it while the control group keeps only 62%.** That is the measurable meaning of "far stronger than it was".

Acceptance criteria A1–A6 plus community sharing — 7 items in all — are executed live by `demo/acceptance.py`, which generates `ACCEPTANCE.md`.

## Layout

```
agora/core/
  trace.py        event ledger (hash-chained, replayable, verifiable)
  sandbox.py      isolated execution environment (own workspace, timeout, optional offline)
  loop.py         agent loop: observe -> think -> act -> verify -> stop
  systemtools.py  hands: ten general capabilities (files/search/shell/git) with effect levels
  tools.py        tool registry + forge (13 domain templates + pluggable coders)
  skills.py       skills as code (version / promote / rollback / retire)
  regression.py   regression suite (one case kept per successful task)
  capital.py      capital book and metrics
  grants.py       grant contracts and audit chain (including destructive level)
  identity.py     agent identity, verifiable credentials, action receipt chain
  memory.py       forgettable memory
  obligations.py  promise ledger
  goals.py        long-horizon goals (milestones, budget, autonomy)
  briefing.py     dissuasion engine and decision briefing
  channels.py     channel intake (file / command)
  community.py    community layer (capability market / joint regression / isolation / reputation / settlement / shared memory)
  llm.py          planning backends and coder backends (rules + shell)
  agent.py        orchestration: task execution, capitalization cycle, autonomous rounds, goal advancement
```

## Connecting real models

The default is a deterministic rule backend (offline and reproducible; tests and acceptance rely on it). To use a real model:

```bash
# Auto-pick the strongest available local model (WorkBuddy HTTP gateway -> Ollama -> others)
agora --llm --home ~/.agora task "Change the owner in ~/todo.md to Xiaoli and add a line: priority high"

# Explicitly allow destructive actions (shell.run / fs.delete)
agora --llm --allow-destructive --home ~/.agora task "Use Python to compute MD5 of these words and write them to out.txt"

# Or pick a backend
AGORA_LLM=1 AGORA_LLM_PROVIDER=ollama agora --llm --home ~/.agora task "..."
AGORA_LLM=1 AGORA_LLM_PROVIDER=kimi-cli agora --llm --home ~/.agora task "..."
```

For the coding kernel, point it at any OpenAI-compatible endpoint:

```bash
agora code "fix the failing tests" --cwd ~/myproj \
  --base-url https://api.example.com/v1 --model your-model --api-key "$API_KEY"
# or via environment
export AGORA_LLM_BASE_URL=https://api.example.com/v1
export AGORA_LLM_API_KEY=sk-...
export AGORA_LLM_MODEL=your-model
agora code "fix the failing tests" --cwd ~/myproj
```

Anthropic `/v1/messages` endpoints (`--protocol anthropic`, e.g. Claude or an Anthropic-compatible gateway) are sent ephemeral prompt-cache breakpoints on the system prompt, the tool schemas and the rolling conversation tail, so later turns of a tool loop bill cached input at a fraction of the price (measured on a compatible gateway: `input=3002 cache_read=2560` on repeat calls). Set `AGORA_PROMPT_CACHE=0` to disable; a gateway that rejects the markers triggers one automatic retry without them.

The planner (`APIPlanner`) and coder (`APICoder`) in `core/models.py` support:
- OpenAI-compatible HTTP endpoints (SSE streaming handled automatically), such as a local WorkBuddy gateway or Ollama;
- a `kimi -p` CLI subprocess backend (`AGORA_LLM_PROVIDER=kimi-cli`).

What happens with a real model (`python3 demo/llm_demo.py`, measured):
- free-form multi-step instructions are split by the model itself into read -> edit -> edit, not by fixed phrasing;
- for a tricky computation the model decides to use `shell.run` with Python — **blocked by the gate without a grant**, executed once granted;
- the model may get the first step wrong, but the loop makes it **read back the file, notice, and redo it another way**;
- when a capability is missing from the template library (say DNA complement), the model requests a forge; `APICoder` writes the script, smoke-tests it on examples, and only then puts it on duty.

## Specification

The full specification is in [SPEC.md](SPEC.md): capability map, capitalization loop mechanics, autonomy ladder, community endgame, acceptance criteria, risk guardrails.

## Status

Implemented and test-covered: the agent loop (observe/think/act/read-back/stop with reason), hands (ten capabilities + effect levels + grant gate + change records), event ledger, sandbox, tool forging (13 domain templates + pluggable real coders), skill versioning and rollback, regression gate, capital book, grant contracts, forgettable memory, promise ledger, agent identity and verifiable credentials, action receipt chain, dissuasion engine and decision briefing, long-horizon goals, channel intake, cross-member capability sharing, joint regression and isolation, reputation and settlement, community layer, the coding kernel (native tool calling, lean tier-based tool catalog, read-before-edit, test protection, nudging, dedup and cap, read-only parallelism, verification-evidence ruling, friction-to-gilding and reuse accounting, context compaction, session persistence, lessons, native large context, retry backoff, pairing-safe compaction, resume, workspace snapshot rollback, model preflight), CLI, full-screen TUI + line-mode terminal interface (`agora ui`), 242 tests, seven end-to-end demos, one acceptance script, one controlled experiment.

Not yet implemented (specified, code pending): filesystem-level sandbox isolation, real-model long-horizon validation, cross-machine community sync.

### Boundaries — don't misread it

- **In default mode, domain tool source comes from a built-in template library**; genuine from-scratch coding needs `AGORA_CODER` wired to a real model. The capitalization mechanics hold up under testing; creative capacity depends on the coder behind it.
- **The sandbox isolates the process environment, not the filesystem.** The agent runs with your own permissions and can read and write anything you can. Destructive actions are held back by the grant gate, not by the sandbox. File isolation must be added before any multi-tenant deployment.

## License

[MIT](LICENSE) © 2026 wuyuanduo
