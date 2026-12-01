"""Fetch and verify corpus A: the English FastAPI docs at a pinned commit."""

from __future__ import annotations

import hashlib
import io
import os
import shutil
import subprocess
import tarfile
import tempfile
from dataclasses import dataclass
from pathlib import Path, PurePosixPath

REPO_URL = "https://github.com/fastapi/fastapi"
PINNED_TAG = "0.165.0"
PINNED_SHA = "05e6df7e906c3decba377c37548019973f40bf15"
DOCS_PREFIX = "docs/en/docs"


@dataclass(frozen=True, slots=True)
class ManifestEntry:
    path: str  # POSIX, relative to the corpus root
    size: int
    sha256: str


def build_manifest(root: Path) -> list[ManifestEntry]:
    """Hash every `*.md` file under `root`, sorted by path (bytewise)."""
    entries = []
    for p in root.rglob("*.md"):
        if p.is_file():
            data = p.read_bytes()
            rel = p.relative_to(root).as_posix()
            entries.append(ManifestEntry(rel, len(data), hashlib.sha256(data).hexdigest()))
    return sorted(entries, key=lambda e: e.path)


def format_manifest(entries: list[ManifestEntry]) -> str:
    return "".join(f"{e.path}\t{e.size}\t{e.sha256}\n" for e in entries)


def parse_manifest(text: str) -> list[ManifestEntry]:
    entries = []
    for line in text.splitlines():
        if line:
            path, size, digest = line.split("\t")
            entries.append(ManifestEntry(path, int(size), digest))
    return entries


def verify_manifest(root: Path, expected: list[ManifestEntry]) -> list[str]:
    """Return human-readable problems (empty list means the corpus matches)."""
    actual = {e.path: e for e in build_manifest(root)}
    want = {e.path: e for e in expected}
    problems = [f"missing: {p}" for p in sorted(want.keys() - actual.keys())]
    problems += [f"unexpected: {p}" for p in sorted(actual.keys() - want.keys())]
    problems += [
        f"modified: {p}" for p in sorted(want.keys() & actual.keys()) if want[p] != actual[p]
    ]
    return problems


def _git(*args: str, cwd: Path) -> bytes:
    env = {k: v for k, v in os.environ.items() if not k.startswith("GIT_")}
    cmd = ["git", "-c", "core.autocrlf=false", "-c", "core.eol=lf", *args]
    return subprocess.run(cmd, cwd=cwd, check=True, capture_output=True, env=env).stdout


def _extract_docs(archive: bytes, dest: Path) -> None:
    """Write regular `*.md` files under `DOCS_PREFIX` from a tar into `dest`.

    Links, absolute or `..` paths and non-Markdown files are skipped.
    """
    root = dest.resolve()
    with tarfile.open(fileobj=io.BytesIO(archive)) as tar:
        for member in tar.getmembers():
            if not member.isreg():
                continue
            name = PurePosixPath(member.name)
            if name.is_absolute() or ".." in name.parts or not name.is_relative_to(DOCS_PREFIX):
                continue
            rel = name.relative_to(DOCS_PREFIX)
            if rel.suffix != ".md":
                continue
            target = (root / rel).resolve()
            if not target.is_relative_to(root):
                continue
            f = tar.extractfile(member)
            if f is None:
                continue
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_bytes(f.read())


def fetch_corpus(dest: Path, *, repo_url: str = REPO_URL, sha: str = PINNED_SHA) -> None:
    """Shallow-fetch exactly `sha` and extract its English `*.md` docs into `dest`.

    `dest` is replaced, so reruns yield an identical file list.
    """
    with tempfile.TemporaryDirectory() as tmp:
        repo = Path(tmp)
        _git("init", "-q", cwd=repo)
        _git("fetch", "-q", "--depth", "1", repo_url, sha, cwd=repo)
        head = _git("rev-parse", "FETCH_HEAD", cwd=repo).decode().strip()
        if head != sha:
            raise RuntimeError(f"fetched {head}, expected {sha}")
        archive = _git("archive", "--format=tar", sha, "--", DOCS_PREFIX, cwd=repo)
    if dest.exists():
        shutil.rmtree(dest)
    dest.mkdir(parents=True)
    _extract_docs(archive, dest)
