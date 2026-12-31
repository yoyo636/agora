# Security Policy

## Supported versions

Only the latest `main` branch and the latest tagged release (`v0.2.x`) receive security fixes. Agora is pre-1.0 software.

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

- **A coding agent executes real commands on your machine.** Without `--sandbox`, `Bash`, `ProcessStart`, `Forge` (generated Python tools) and shell-based checks run with the permissions of your OS user.
- **Optional container sandbox (`agora code --sandbox docker|podman`).** Every `Bash` command (and `TestRun`, which runs through `Bash`) executes in a disposable container: the workspace is bind-mounted at `/work` as the working directory, with `--cap-drop=ALL`, `--security-opt=no-new-privileges`, `--pids-limit 256`, `--memory 1g`, `--cpus 2`, `--user <uid>:<gid>` and `--network none` unless `--sandbox-network` is passed. Only `HOME=/tmp` and `TMPDIR=/tmp` are injected as environment variables. The container is removed after each command (`--rm`) and force-removed when it times out.
  - **Fail closed:** a missing runtime binary or an unreachable daemon exits with code 2 before any model call and prints `refusing to run model commands unsandboxed`; there is no silent fallback to host execution.
  - **What is NOT inside this boundary:** `ProcessStart` is refused in sandbox mode because it would run on the host. `HttpRequest` / `HttpBatch` / `SqliteQuery` / `Read` / `Write` / `Edit` / `Glob` / `Grep` / `ViewImage`, the Blender/Godot domain tools and forged Python tools still execute in the host process with your user permissions (and the HTTP tools reach the network directly). Treat `--sandbox` as a boundary for shell commands, not for everything the agent can do.
  - **The image defines the toolchain:** default `python:3.12-slim`; pull it beforehand or pass `--sandbox-image <your image>`. Only the workspace is mounted — host paths outside it are absent, and files written in `/work` persist on the host owned by your uid/gid. Dependency installs inside the container need `--sandbox-network`.
- `--allow-destructive`, `bypassPermissions` modes, or hand-edited grant files widen what the agent can do without asking. Use them only in disposable directories/containers.
- Snapshots (`--no-snapshot` to disable) help roll back tracked workspace file edits; they do **not** undo network side effects (emails, API calls, deployed resources, external DB writes) or files outside the workspace root.
- `Read`/`Glob`/`Grep` path resolution and file edits target the working directory; do not assume they defend against a malicious model crafting symlinks in untrusted directories. When evaluating untrusted code or models, run Agora inside a container or VM — `--sandbox docker|podman` covers shell commands only, so for a full boundary run the whole agent in a container/VM.
- Session transcripts (`sessions/*.jsonl`) and traces (`traces/events.jsonl`) can contain file contents and prompts. Do not commit your `.agora/` home directory to a public repository.
