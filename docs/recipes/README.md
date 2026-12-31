# Recipes

Short, runnable walkthroughs: local Ollama with model-tier comparison, the backend domain pack, and the Blender domain pack. Each recipe shows the exact command, what the kernel does with it, how to check the result yourself, and which knobs matter. Every recipe states its verified environment and the real output measured when it was executed (2026-12-31, macOS / Python 3.13.12 / Blender 5.2.2 / Ollama `qwen2.5:3b` / `sensenova-6.9-flash`).

| Recipe | Domain flag | Needs |
|---|---|---|
| [Local Ollama + model tiers](local-ollama-model-tiers.md) | none | Ollama + a small local model, no API key |
| [Backend service hardening](backend-hardening.md) | `--domain backend` | Python 3 stdlib only |
| [Blender asset pipeline](blender-asset-pipeline.md) | `--domain blender` | Blender 4.x/5.x on `PATH` |

All recipes assume `agora` is installed (`uv tool install "git+https://github.com/yoyo636/agora"` or `pipx install "git+https://github.com/yoyo636/agora"`). Running from a checkout, replace `agora` with `python3 -m agora.cli`.

## Common flags used in the recipes

| Flag | What it does |
|---|---|
| `--cwd PATH` | Project directory the kernel works in; everything is resolved relative to it. |
| `--domain NAME` | Loads a specialist playbook (tools, rules, verification contract) for `blender`, `game`, or `backend`. `agora domains` lists them. |
| `--verbose` | Prints every tool step to stdout (`[ok ] Write  …`). Without it, an interactive terminal gets a one-line progress trace per tool on stderr while stdout stays clean. |
| `--prices input,cache_read,output` | CNY per 1M tokens. Turns on the end-of-run `usage: … est_cost=¥…` line. |
| `--max-cost CNY` | Hard stop before any new tool work once the running cost estimate reaches this value. Needs `--prices`. |
| `--resume ID` | Continue a saved session (id is printed at the end of each run). |
| `--no-snapshot` | Skip the pre-run workspace snapshot. By default a snapshot is taken so `agora rollback <id>` can undo a bad run. |
| `--protocol anthropic` | Use `/v1/messages` instead of OpenAI chat-completions. Auto-applies prompt-cache breakpoints (see the main README). |

Recipes deliberately keep examples small, so you can run them end-to-end and read the transcripts before pointing Agora at your own work.

## Execution status

| Recipe | Executed? | What was run | Result |
|---|---|---|---|
| Local Ollama + model tiers | yes, live | `agora model-tier` / `--model-tier weak / strong / off` / `--probe-model` / `agora code` on `qwen2.5:3b` | tier `weak`, probe score 100 in 5.37s; task finished `ok=True` in 3 iterations / 14 tool calls, `input=8,018 output=599` |
| Backend hardening | yes, live | starter bug reproduced locally; `agora code --domain backend` on `sensenova-6.9-flash` | bug reproduced (retry double-charged, concurrent pair overdrew to -50); agent fixed it; after the domain evidence gate the run proved the fix with `HttpBatch` + 2× `SqliteQuery` read-back (21 iterations / ¥0.1212) |
| Blender asset pipeline | yes, live | `agora code --domain blender` on `sensenova-6.9-flash`, Blender 5.2.2 | 6 iterations / 7 tool calls, `ok=True`, `est_cost=¥0.0435`; `BlenderInspect` on `.blend` + `.glb`, `BlenderRender`, `ViewImage` |
