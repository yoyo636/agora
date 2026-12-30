# Security Policy

## Supported versions

Only the latest `main` branch and the latest tagged release (`v0.1.x`) receive security fixes. Agora is pre-1.0 software.

## Reporting a vulnerability

**Do not open a public issue for security vulnerabilities or leaked credentials.**

Please use GitHub's private vulnerability reporting:

https://github.com/yoyo636/agora/security/advisories/new

Include:
- affected file(s) and commit/release tag,
- reproduction steps or proof of concept,
- impact (e.g. arbitrary command execution outside approval policy, path traversal outside workspace, secret leakage in traces/logs).

You can expect an acknowledgement on a best-effort basis (target: within 7 days). There is no formal bug bounty program. Never post a real API key in a report — redact secrets before sharing logs.

## Security model and known limits (honest notes)

- **A coding agent executes real commands on your machine.** `Bash`, `ProcessStart`, `Forge` (generated Python tools) and shell-based checks run with the permissions of your OS user unless an external sandbox is used.
- `--allow-destructive`, `bypassPermissions` modes, or hand-edited grant files widen what the agent can do without asking. Use them only in disposable directories/containers.
- Snapshots (`--no-snapshot` to disable) help roll back tracked workspace file edits; they do **not** undo network side effects (emails, API calls, deployed resources, external DB writes) or files outside the workspace root.
- `Read`/`Glob`/`Grep` path resolution and file edits target the working directory; do not assume they defend against a malicious model crafting symlinks in untrusted directories. When evaluating untrusted code or models, run Agora inside a container or VM.
- Session transcripts (`sessions/*.jsonl`) and traces (`traces/events.jsonl`) can contain file contents and prompts. Do not commit your `.agora/` home directory to a public repository.
