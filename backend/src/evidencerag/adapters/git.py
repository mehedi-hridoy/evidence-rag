"""Current git commit, for run provenance (ADR-0028 §5). Blocking: call outside async code."""

import subprocess
from pathlib import Path

from evidencerag.domain.canonical import sha256_hex


class GitError(RuntimeError):
    pass


def current_commit(cwd: Path | None = None) -> str:
    """Full commit hash. A dirty tree appends ``-dirty-<12 hex of the diff>``, so a resume on
    different uncommitted code is detected."""

    def git(*args: str) -> str:
        try:
            return subprocess.run(
                ["git", *args], cwd=cwd, check=True, capture_output=True, text=True, timeout=30
            ).stdout
        except (subprocess.CalledProcessError, OSError, subprocess.TimeoutExpired) as exc:
            raise GitError(f"cannot read git state ({' '.join(args)}): {exc}") from exc

    commit = git("rev-parse", "HEAD").strip()
    status = git("status", "--porcelain")
    if not status:
        return commit
    digest = sha256_hex((git("diff", "HEAD") + "\0" + status).encode("utf-8", "replace"))
    return f"{commit}-dirty-{digest[:12]}"
