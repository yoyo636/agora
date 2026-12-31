# Releasing Agora (PyPI)

PyPI releases go through **Trusted Publishing (OIDC)** — no long-lived API token is stored in the repository.
The workflow lives at `.github/workflows/publish-pypi.yml` and is triggered manually with `workflow_dispatch`.

## One-time setup (maintainer)

1. Sign in to PyPI and open **Publishing** → **Add a new pending publisher**:
   <https://pypi.org/manage/account/publishing/>
   - PyPI Project Name: `agora-agent`
   - Owner: `yoyo636`
   - Repository name: `agora`
   - Workflow name: `publish-pypi.yml`
   - Environment name: `pypi`
2. In the GitHub repository, create the `pypi` environment under **Settings → Environments** if you want
   extra protection (required reviewers). If you skip this, GitHub creates the environment on first run.
3. Confirm the package name is still available on PyPI: <https://pypi.org/project/agora-agent/>
   (it was `404` when the pending publisher was prepared).

The pending publisher only authorises the exact `owner/repo` + workflow file + `pypi` environment triple above.

## Release checklist

1. Bump the version in **both** places to the same value:
   - `pyproject.toml` → `[project] version`
   - `agora/__init__.py` → `__version__`
2. Run the full test suite locally from the repository root:
   ```bash
   python3 -m unittest discover -s tests
   ```
3. Commit and push to `main` (CI runs the 3.9 / 3.11 / 3.13 matrix).
4. GitHub → **Actions → Publish to PyPI → Run workflow** on `main`.
   The workflow checks version consistency, runs the tests, builds sdist + wheel with `python -m build`,
   and publishes via `pypa/gh-action-pypi-publish@release/v1`.
5. Verify the release:
   ```bash
   python3 -m pip install --no-cache-dir agora-agent==<version>
   agora --help
   ```
6. Create the matching GitHub Release + tag if it has not been created yet.

## Local dry-run before dispatching

```bash
python3 -m venv /tmp/build-venv && /tmp/build-venv/bin/pip install -U build
/tmp/build-venv/bin/python -m build --outdir /tmp/agora-dist .
python3 -m venv /tmp/install-venv && /tmp/install-venv/bin/pip install /tmp/agora-dist/*.whl
/tmp/install-venv/bin/agora --help
```

Sanity-check that the wheel contains the current CLI surface, for example `agora code --help | grep vision`.
