# Local Ollama + model tiers (`--model-tier auto` / `weak` / `--probe-model`)

Point the coding kernel at a local Ollama endpoint, inspect how the model gets classified, and compare the automatic profile, a forced profile and the live micro-probe — no API key, no network.

## Verified environment

- macOS (Apple silicon, 8 cores), Python 3.13.12, Ollama with `qwen2.5:3b` and `qwen3:4b` pulled.
- Every command and output snippet below was executed on this machine on 2026-12-31 with `agora code` and `agora model-tier` (the `agora ui` options are taken from `agora ui --help`; the interactive REPL itself is not scripted here). Linux/Windows behave the same; only the Ollama install step differs.
- Expected verification signal: `agora model-tier` prints the tier and active/deferred tool lists; a `code` run ends with `session=… ok=True reason=model finished`, a `usage:` line and the created file.

## Prerequisites

```bash
ollama serve                     # or the Ollama app
ollama pull qwen2.5:3b           # any tool-capable chat model works; qwen2.5:3b is the default
curl -s http://localhost:11434/api/tags | head -c 200   # smoke check
```

## 1. Inspect the classification (`agora model-tier`)

```bash
agora model-tier qwen2.5:3b
```

Output on `qwen2.5:3b` (abridged to the lines that matter):

```
model: qwen2.5:3b -> tier=weak (source=rules)
reasons: Parameter size 3.0B (<=4B) (-50)
settings: temperature=0.1 max_iterations=70 max_nudges=6 plateau_grace=2 max_tool_result=5000 chars vision=False
active tools (12, ~1731 schema tokens): Read, Write, Edit, Glob, Grep, Bash, TodoWrite, ProcessStart, ProcessLogs, ProcessStop, TestRun, ToolLoad
deferred tools (14, reachable via ToolLoad or direct call): FindSymbol, Forge, GitDiff, HttpBatch, HttpRequest, ImageStats, JsonQuery, MultiEdit, ProcessList, SqliteQuery, SyntaxCheck, Talos, ViewImage, WebFetch
```

`--json` prints the same data as JSON (`tier`, `label`, `source`, `reasons`, `active_tools`, `deferred_tools`, `approx_tool_schema_tokens`, `vision`). `agora model-tier qwen3:4b` also classifies as `weak` (`Parameter size 4.0B (<=4B)`).

Classification is deterministic and offline by default: model-id rules (parameter size parsed from `qwen2.5:3b`, MoE `Nb-aMb` / `NxMb`, gateway family names) score the model; see `agora/core/modeltuning.py`.

## 2. Compare `--model-tier auto | weak | strong | off`

| Invocation | Result (`qwen2.5:3b`) | What changes |
|---|---|---|
| default (`--model-tier auto`) | `tier=weak (source=rules)` | Rules decide from the model id. |
| `--model-tier weak` | `tier=weak (source=override)`, `reasons: explicit --model-tier` | Same profile as auto here — forcing it does not change anything. |
| `--model-tier strong` | `tier=strong (source=override)` | 24 active tools (~3,633 schema tokens), `temperature=0.2 max_iterations=50 max_nudges=2 plateau_grace=3 max_tool_result=12000 vision=True`. |
| `--model-tier off` | `tier=off (source=-)`, 25 tools (~3,792 tokens), `deferred=0` | Legacy behaviour: no profile at all; even `Forge` / `Talos` are exposed. |

```bash
agora model-tier qwen2.5:3b --model-tier weak
agora model-tier qwen2.5:3b --model-tier strong
agora model-tier qwen2.5:3b --model-tier off
```

Use `--model-tier weak` to pin a small model you do not want reclassified, `--model-tier strong` if a local model is actually capable but its name hides the size, and `--model-tier off` only to reproduce legacy kernel behaviour.

## 3. Compare the live micro-probe (`--probe-model`)

`agora code --probe-model` asks two tiny tool-free questions (strict JSON formatting + fixing an `IndexError` in `first([])`) and caches the score for 24h in `<home>/model_tiers.json`.

```bash
agora code "Reply with the single word: pong" --cwd /tmp/agora-ollama-probe \
  --model qwen2.5:3b --probe-model --max-iterations 2
```

Observed on `qwen2.5:3b` (first run, nothing cached):

```
[model-tier] live micro-probe score=100 (5.37s)
[model-tier] tier=weak (source=probe+rules) active_tools=12 deferred_tools=14 temp=0.10 max_iter=2
```

Reading it: the probe says the model follows those two micro-instructions well (score 100), but `source=probe+rules` still resolves to `weak` because the parsed parameter size (3B) outweighs the probe — a 3B model gets the small tool set and short tool-result caps regardless. The probe matters most for models whose names give no size hint (custom local names, gateways); on the second run you see the cached score and no probe latency.

## 4. Run a real task

```bash
mkdir -p /tmp/agora-ollama-demo
agora code "Write hello.py that prints hello and the current date; then run it with python3 and fix it if it fails." \
  --cwd /tmp/agora-ollama-demo --model qwen2.5:3b --verbose --max-iterations 16
```

What happens:

1. Preflight checks the model is reachable (`--skip-preflight` bypasses it; on failure it prints `模型预检未通过：…`).
2. The kernel snapshots the working directory (undo with `agora rollback <session-id> --cwd /tmp/agora-ollama-demo`).
3. The model calls `Write` then `Bash` to run the file; if the output contradicts the request, the loop reads the file back and edits it.
4. You get the final answer, a `session=` summary, a `usage:` line (plus `est_cost=¥…` when `--prices` is set), the snapshot summary and the rollback command.

`--verbose` streams each step to stdout:

```
[ok ] Write      Wrote 3 lines to /private/tmp/agora-ollama-demo/hello.py (created)
[ok ] Bash       Hello 2026-12-31 [exit 0]
```

Without `--verbose`, an interactive terminal (stderr is a tty) shows a per-tool progress line on stderr — `  ✓ Write  0.42s  …` — while stdout stays limited to the final answer and the `---` summary block.

**Measured on this walkthrough (one live run):** `ok=True reason=model finished` in 3 iterations / 14 tool calls, `usage: input=8,018 cache_read=0 output=599`. The model wrote `hello.py`, ran it, read it back, then switched to `datetime.now()` and re-ran it. It also wasted calls on `TestRun` (no project test command to detect) and `ProcessLogs` / `ProcessStop` for a process it never started — the per-step trace makes that visible, which is exactly what the weak-tier bounds are for. The run promoted one reusable procedure skill (`repair_TestRun`) into the agent home.

## 5. Interactive use

```bash
agora ui --plain --model qwen2.5:3b --cwd /tmp/agora-ollama-demo
```

`--plain` is the stdlib line REPL (`/model`, `/resume`, `/status`, `/diff`, `/rollback`, `/exit` …); `agora ui` without flags opens the full-screen TUI when Textual is installed and a TTY is present, otherwise falls back to plain mode with a one-line reason. `agora ui --help` lists keys and slash commands.

## Knobs that matter on small models

| Knob | Why |
|---|---|
| `--num-ctx 8192` | Default local context is 16384 tokens. Lower it on tight RAM; the compaction budget follows `--num-ctx` unless `--context-tokens` is set. |
| `--max-iterations 40` | Cap a model that keeps retrying. Default comes from the tier profile (70 on weak, 50 on strong). |
| `--temperature 0.1` | Default on weak; raise for brainstorming, not for edits. |
| `--resume <id>` | Continue after an interruption without redoing finished steps. |
| `--model-tier weak\|medium\|strong\|off` | Override the classifier when you know better. |
| `--probe-model` | Refine an ambiguous classification with a cached two-question live probe. |

## Honest expectations

A 3B local model is good for single-file scripts and small edits; it will loop or misread larger repos. When it does, the transcript shows the exact step where it went wrong, and `--max-iterations` plus the plateau stop keep the run bounded. For multi-file work, use a stronger model or the fastest hosted model you can reach (see `--prices` / `--max-cost` in the main README to keep its cost predictable).

## Troubleshooting

- `模型预检未通过：…` (preflight failed): make sure `ollama serve` is running and the model name matches `ollama list`, or pass `--base-url http://localhost:11434/v1 --api-key ollama`.
- First response is slow: the model is loading into memory; later turns reuse it.
- Context overflow warnings: lower `--num-ctx` and let compaction kick in, or use a smaller task.
