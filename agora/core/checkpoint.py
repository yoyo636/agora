"""Workspace snapshots so a daily-driver agent can be undone.

Before a kernel run touches a project, we copy the source-sized files (skipping
``.git``, virtualenvs, build outputs and large binaries) into the agent's home.
Afterwards we can tell exactly what changed and roll back every modification,
deletion and creation the session made — including changes made via Bash.
"""

from __future__ import annotations

import hashlib
import shutil
from pathlib import Path
from typing import Any, Dict, List, Optional

from .devtools import SKIP_DIRS
from .util import ensure_dir, now, read_json, write_json

MAX_FILE_BYTES = 2 * 1024 * 1024
MAX_TOTAL_BYTES = 200 * 1024 * 1024


def _hash_file(path: Path) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as fh:
        for chunk in iter(lambda: fh.read(65536), b""):
            h.update(chunk)
    return h.hexdigest()


class WorkspaceSnapshot:
    def __init__(self, root: Path, store_dir: Path, max_total_bytes: int = MAX_TOTAL_BYTES):
        self.root = Path(root).resolve()
        self.store_dir = Path(store_dir)
        self.files_dir = self.store_dir / "files"
        self.manifest_path = self.store_dir / "manifest.json"
        self.max_total_bytes = max_total_bytes
        self.manifest: Dict[str, Any] = {}
        if self.manifest_path.exists():
            self.manifest = read_json(self.manifest_path, {}) or {}

    def _ignored(self, rel: Path) -> bool:
        return any(part in SKIP_DIRS or part.startswith(".agora") for part in rel.parts[:-1]) or rel.name in SKIP_DIRS

    def _eligible(self, path: Path) -> bool:
        try:
            rel = path.relative_to(self.root)
        except ValueError:
            return False
        if self._ignored(rel):
            return False
        try:
            st = path.stat()
        except OSError:
            return False
        return path.is_file() and st.st_size <= MAX_FILE_BYTES

    def _walk(self) -> List[Path]:
        import os

        out: List[Path] = []
        for dirpath, dirnames, filenames in os.walk(self.root):
            dirnames[:] = sorted(d for d in dirnames if d not in SKIP_DIRS and not d.startswith(".agora"))
            for name in sorted(filenames):
                p = Path(dirpath) / name
                if self._eligible(p):
                    out.append(p)
        return out

    def capture(self) -> Dict[str, Any]:
        if self.manifest:
            return self.manifest
        if self.manifest_path.exists():
            self.manifest = read_json(self.manifest_path, {}) or {}
            if self.manifest:
                return self.manifest
        ensure_dir(self.files_dir)
        hashes: Dict[str, str] = {}
        total = 0
        truncated = False
        for path in self._walk():
            try:
                size = path.stat().st_size
            except OSError:
                continue
            if total + size > self.max_total_bytes:
                truncated = True
                break
            rel = path.relative_to(self.root).as_posix()
            target = self.files_dir / rel
            target.parent.mkdir(parents=True, exist_ok=True)
            try:
                shutil.copyfile(path, target)
                hashes[rel] = _hash_file(target)
                total += size
            except OSError:
                continue
        self.manifest = {
            "cwd": str(self.root),
            "created_at": now(),
            "files": hashes,
            "bytes": total,
            "truncated": truncated,
        }
        write_json(self.manifest_path, self.manifest)
        return self.manifest

    def diff(self) -> Dict[str, List[str]]:
        """Compare current workspace against the snapshot."""
        original: Dict[str, str] = (self.manifest or {}).get("files", {})
        current: Dict[str, str] = {}
        for path in self._walk():
            try:
                current[path.relative_to(self.root).as_posix()] = _hash_file(path)
            except OSError:
                continue
        return {
            "modified": sorted(k for k in current if k in original and current[k] != original[k]),
            "deleted": sorted(k for k in original if k not in current),
            "created": sorted(k for k in current if k not in original),
        }

    def restore(self) -> Dict[str, Any]:
        if not self.manifest and self.manifest_path.exists():
            self.manifest = read_json(self.manifest_path, {}) or {}
        if not self.manifest_path.exists() or not isinstance(self.manifest.get("files"), dict):
            return {
                "restored": [],
                "removed_created": [],
                "failed": ["snapshot manifest missing or invalid; refusing to touch workspace"],
                "clean": False,
            }
        change = self.diff()
        restored: List[str] = []
        removed: List[str] = []
        failed: List[str] = []

        for rel in change["deleted"] + change["modified"]:
            src = self.files_dir / rel
            dst = self.root / rel
            try:
                dst.parent.mkdir(parents=True, exist_ok=True)
                shutil.copyfile(src, dst)
                restored.append(rel)
            except OSError:
                failed.append(rel)

        for rel in change["created"]:
            dst = self.root / rel
            try:
                dst.unlink()
                removed.append(rel)
            except OSError:
                failed.append(rel)

        after = self.diff()
        return {
            "restored": restored,
            "removed_created": removed,
            "failed": failed,
            "clean": not any(after.values()),
        }

    def summary(self, change: Optional[Dict[str, List[str]]] = None) -> str:
        change = change or self.diff()
        return "%d modified, %d deleted, %d created" % (
            len(change["modified"]), len(change["deleted"]), len(change["created"])
        )
