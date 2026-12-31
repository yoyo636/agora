# Local Ollama setup (no API key)

Run the coding kernel entirely on your machine with a small local model. Useful for offline work, trying Agora's tool loop for free, and seeing how the weak-tier profile trims the tool set for small models.

## Prerequisites

```bash
ollama serve                     # or the Ollama app
ollama pull qwen2.5:3b           # any tool-capable chat model works; qwen2.5:3b is the default
```

Confirm the endpoint answers:

```bash
curl -s http://localhost:11434/api/tags | head -c 200
```

## 1. See what tier the model gets

```bash
agora model-tier qwen2.5:3b
```

On a 3B model this prints `tier=weak (source=rules)`, `max_iterations=70`, `max_tool_result=5000 chars`, `vision=False`, and a 12-tool active set (~1.7k schema tokens) instead of the 17+ tools a strong model receives. Small models get fewer tool definitions, shorter tool results, lower temperature and plateaus are stopped earlier — that is the "adapts to model capability" part.

If rules misjudge a fine-tuned or oddly named model, force the profile with `--model-tier weak|medium|strong`, or ask for a live two-question probe with `--probe-model` (cached for 24h in `<home>/model_tiers.json`).

## 2. Run a task

```bash
mkdir -p /tmp/agora-ollama-demo && cd /tmp/agora-ollama-demo
agora code "Write hello.py that prints hello plus the current date, run it, and fix it if it fails" \
  --cwd /tmp/agora-ollama-demo --model qwen2.5:3b --verbose
```

What happens:

1. Preflight checks the model is reachable (`--skip-preflight` bypasses it).
2. The kernel snapshots the working directory (undo with `agora rollback <session-id>`).
3. The model calls `Write`, then `Bash` to run the file; if the output contradicts the request, the loop reads the file back and edits it.
4. At the end you get the final answer, a `session=` summary, a `usage:` line (with `est_cost=¥…` added when `--prices` is set), and the snapshot summary with a rollback command.

`--verbose` streams every step to stdout, one line each:

```
[ok ] Write      hello.py
[ok ] Bash       hello 2026-12-31
```

Without `--verbose`, an interactive terminal (stderr is a tty) shows a per-tool progress line on stderr instead — `  ✓ Write  0.42s  …` — and stdout carries only the final answer plus the `---` summary block, so scripts and benchmarks can parse it.

## 3. Interactive use

```bash
agora ui --plain --model qwen2.5:3b --cwd /tmp/agora-ollama-demo
```

`--plain` is the stdlib line REPL (`/model`, `/resume`, `/status`, `/diff`, `/rollback`, `/exit` …); `agora ui` without flags opens the full-screen TUI when Textual is installed, otherwise falls back to plain mode with a one-line reason. `agora ui --help` lists the keys and slash commands.

## Knobs that matter on small models

| Knob | Why |
|---|---|
| `--num-ctx 8192` | Default local context is 16384 tokens. Lower it on tight RAM; the compaction budget follows `--num-ctx` unless `--context-tokens` is set. |
| `--max-iterations 40` | Cap a model that keeps retrying. The default comes from the tier profile. |
| `--temperature 0.1` | Default on weak tier; raise for brainstorming, not for edits. |
| `--resume <id>` | Continue after an interruption without redoing finished steps. |

## Measured on this walkthrough

One live run of the command above (qwen2.5:3b via Ollama, 2026-12-31, fresh home): finished `ok=True reason=model finished` in 3 iterations / 14 tool calls, `usage: input=8,018 cache_read=0 output=599`. The model wrote `hello.py`, ran it, read it back, then switched to `datetime.now()` and re-ran it. It also wasted three calls each round on `TestRun` (no project test command to detect) and `ProcessLogs`/`ProcessStop` for a process it never started — the per-step trace makes that visible, which is the point of the weak-tier profile bounding the run rather than hiding it. The same run promoted one reusable procedure skill (`repair_TestRun`) into the agent home.

## Honest expectations

A 3B local model is good for single-file scripts and small edits; it will loop or misread larger repos. When it does, the transcript shows the exact tool step where it went wrong, and `--max-iterations` plus the plateau stop keep the run bounded. For multi-file work, use a stronger model or the fastest hosted model you can reach (see the main README's `--prices`/`--max-cost` knobs to keep its cost predictable).

## Troubleshooting

- `模型预检未通过：…` (preflight failed): make sure `ollama serve` is running and the model name matches `ollama list`, or pass `--base-url http://localhost:11434/v1 --api-key ollama`.
- First response is slow: the model is loading into memory; subsequent turns reuse it.
- Context overflow warnings: lower `--num-ctx` and let compaction kick in, or use a smaller task.
