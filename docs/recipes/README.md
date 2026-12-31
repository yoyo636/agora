# Recipes

Short, runnable walkthroughs for the three specialist domains Agora ships playbooks for. Each recipe shows the exact command, what the kernel does with it, how to check the result yourself, and which knobs matter.

| Recipe | Domain flag | Needs |
|---|---|---|
| [Local Ollama setup](local-ollama.md) | none | Ollama + a small local model, no API key |
| [Backend service hardening](backend-service-hardening.md) | `--domain backend` | Python 3 stdlib only |
| [Blender asset pipeline](blender-asset-pipeline.md) | `--domain blender` | Blender 4.x/5.x on `PATH` |

All recipes assume `agora` is installed (`uv tool install "git+https://github.com/yoyo636/agora"` or `pipx install "git+https://github.com/yoyo636/agora"`). Running from a checkout, replace `agora` with `python3 -m agora.cli`.

## Common flags used in the recipes

| Flag | What it does |
|---|---|
| `--cwd PATH` | Project directory the kernel works in; everything is resolved relative to it. |
| `--domain NAME` | Loads a specialist playbook (tools, rules, verification contract) for `blender`, `game`, or `backend`. `agora domains` lists them. |
| `--verbose` | Prints every tool step with duration and a snippet of its output on stderr. Without it, interactive terminals get a one-line progress trace per tool. |
| `--prices input,cache_read,output` | CNY per 1M tokens. Turns on the end-of-run `usage: … est_cost=¥…` line. |
| `--max-cost CNY` | Hard stop before any new tool work once the running cost estimate reaches this value. Needs `--prices`. |
| `--resume ID` | Continue a saved session (id is printed at the end of each run). |
| `--no-snapshot` | Skip the pre-run workspace snapshot. By default a snapshot is taken so `agora rollback <id>` can undo a bad run. |
| `--protocol anthropic` | Use `/v1/messages` instead of OpenAI chat-completions. Auto-applies prompt-cache breakpoints (see the main README). |

Recipes deliberately keep examples small, so you can run them end-to-end and read the transcripts before pointing Agora at your own work.
