# Corpus A: FastAPI documentation

English Markdown docs of FastAPI at a pinned commit (PRD §13). The pin keeps the golden set reproducible (EVAL-4).

| Field | Value |
|---|---|
| Repository | https://github.com/fastapi/fastapi |
| Tag | `0.165.0` |
| Commit SHA | `05e6df7e906c3decba377c37548019973f40bf15` |
| Commit date | 2026-11-18 (19:13:45 UTC) |
| License | MIT (verified in `LICENSE` at that SHA; Copyright (c) 2018 Sebastián Ramírez) |
| Scope | `docs/en/docs/**/*.md` only (no translations, images, or other files) |
| Files | 159 |
| Total size | 1,536,725 bytes (about 1.47 MiB) |
| Manifest | `docs/corpus/fastapi-manifest.tsv` (path, size, SHA-256; sorted by path) |

## Fetch and verify

From `backend/`:

```
uv run evidencerag fetch-corpus-a                   # shallow-fetch the pinned SHA, replace corpus/fastapi/, verify
uv run evidencerag fetch-corpus-a --verify          # check existing files against the manifest, no network
uv run evidencerag fetch-corpus-a --write-manifest  # regenerate the manifest (only when changing the pin)
```

Output goes to the git-ignored `corpus/fastapi/` at the repo root, with paths relative to `docs/en/docs/`. The fetch uses `git fetch --depth 1 <repo> <sha>` and fails if the fetched commit differs from the pin. Verify exits non-zero on missing, unexpected, or modified files.
