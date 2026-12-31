# Contributing to Agora

Thanks for considering contributing. Agora is a young, solo-maintained open-source project (MIT, Python 3.9+, standard library core). Honest, small, verifiable contributions matter much more here than big speculative rewrites.

## Ground rules

1. **No fabricated claims.** Every capability claim in the README, docs, or benchmarks must be backed by code, a unit test, or a reproducible run saved under `benchmarks/results/`.
2. **Verification beats narration.** A coding-agent feature should come with a deterministic test (see `tests/`), not just a good prompt.
3. **Keep the core dependency-free.** Core runtime (`agora/core/`) uses the Python standard library only. Optional extras belong behind optional imports.
4. **Keep tools lean.** More tools must not mean an ever-growing upfront tool schema. Prefer compact descriptions and defer niche tools via the model-tier profile (`ToolLoad`).

## Set up a dev environment

Requires Python 3.9+ and Git. Blender and Godot are only needed for domain-tool tests or 3D training tasks (those tests skip cleanly when binaries are absent).

```bash
git clone https://github.com/yoyo636/agora.git
cd agora
python3 -m venv .venv
.venv/bin/pip install -e .
# Optional TUI dependency:
# .venv/bin/pip install -r requirements-tui.txt

# Run the full unit test suite (what CI runs on Python 3.9 / 3.11 / 3.13):
env -u PYTHONPATH .venv/bin/python -m unittest discover -s tests -v
```

> Note: unsetting `PYTHONPATH` avoids leaking an unrelated host package path into subprocess tests.

## Where things live

| Path | Responsibility |
|---|---|
| `agora/core/kernel.py` | The coding loop (`agora code`): tool loop, nudges, verification gap check, compaction, plateau stop |
| `agora/core/devtools.py` | Core tools (`Read`, `Write`, `Edit`, `Glob`, `Grep`, `Bash`, `TodoWrite`, `Forge`, `Talos`) |
| `agora/core/runtime.py` | Process/HTTP/SQLite runtime tools (`ProcessStart`, `HttpRequest`, `SqliteQuery`, ...) |
| `agora/core/extratools.py` | Extra compact coding tools (`MultiEdit`, `TestRun`, `HttpBatch`, `GitDiff`, `WebFetch`, `JsonQuery`, `FindSymbol`, `ImageStats`, ...) |
| `agora/core/domaintools.py` | Blender and Godot closed-loop verification tools |
| `agora/core/modeltuning.py` | Model auto-classification (`strong` / `medium` / `weak`) and per-tier tool/prompt budgets |
| `agora/core/domains.py` | Domain packs (playbooks, verification contracts, lesson rules) |
| `training/` | Specialist arena tasks, golden solutions, hidden oracles and runner (`harness.py`) |
| `benchmarks/` | Reproducible paired benchmark runners and saved results |

## Releases

PyPI publishing uses OIDC trusted publishing via `.github/workflows/publish-pypi.yml`. The one-time PyPI
pending-publisher setup and the release checklist live in [`docs/RELEASING.md`](docs/RELEASING.md).

## Good first areas

Browse GitHub issues labelled [`good first issue`](https://github.com/yoyo636/agora/issues?q=is%3Aissue+is%3Aopen+label%3A%22good+first+issue%22) or [`help wanted`](https://github.com/yoyo636/agora/issues?q=is%3Aissue+is%3Aopen+label%3A%22help+wanted%22). In particular we welcome:

- New **arena tasks** with a broken `seed`, a verified `golden` solution and a deterministic hidden `oracle` (run `training/harness.py selftest` so seed fails and golden passes).
- **Benchmark reproductions** on your own hardware / API key using `benchmarks/ab_compare.py` (submit results with the `Benchmark report` issue template).
- Additional model-id rules for `--model-tier auto` in `agora/core/modeltuning.py` — include why the model fits that tier (e.g. over-verification tendency, parameter count, instruction-following quirks), not just vibes.
- Docs examples and translations that match verified behaviour.

## Pull request checklist

1. Fork and branch from `main` (`git checkout -b short-description`).
2. Keep the PR focused on one concern. Avoid unrelated formatting churn.
3. Add or update tests; make sure `python -m unittest discover -s tests` passes locally on at least Python 3.9+ syntax (no 3.10-only syntax in `agora/core/`).
4. If you change benchmark numbers, commit the raw JSON results and state exact model, endpoint, context window, thinking budget, max output tokens and temperature.
5. Open a PR and fill in the PR template. Expect review from a single maintainer — response times are best-effort, not guaranteed SLAs.

## Code of conduct & security

By participating you agree to `CODE_OF_CONDUCT.md`. Please report security issues privately per `SECURITY.md` rather than in public issues.
