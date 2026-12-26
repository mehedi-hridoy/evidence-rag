import hashlib
import io
import tarfile
from pathlib import Path

from evidencerag.adapters.corpus.fastapi_docs import (
    ManifestEntry,
    _extract_docs,
    build_manifest,
    format_manifest,
    parse_manifest,
    verify_manifest,
)


def _make(root: Path) -> None:
    (root / "b").mkdir()
    (root / "b" / "x.md").write_text("hello")
    (root / "a.md").write_text("abc")
    (root / "skip.png").write_bytes(b"\x00")


def test_manifest_sorted_and_hashed(tmp_path: Path) -> None:
    _make(tmp_path)
    entries = build_manifest(tmp_path)
    assert [e.path for e in entries] == ["a.md", "b/x.md"]
    assert entries[0] == ManifestEntry("a.md", 3, hashlib.sha256(b"abc").hexdigest())


def test_manifest_roundtrip_is_byte_identical(tmp_path: Path) -> None:
    _make(tmp_path)
    text = format_manifest(build_manifest(tmp_path))
    assert format_manifest(parse_manifest(text)) == text
    assert text == format_manifest(build_manifest(tmp_path))


def test_verify_detects_problems(tmp_path: Path) -> None:
    _make(tmp_path)
    expected = build_manifest(tmp_path)
    assert verify_manifest(tmp_path, expected) == []
    (tmp_path / "a.md").write_text("changed")
    (tmp_path / "new.md").write_text("n")
    (tmp_path / "b" / "x.md").unlink()
    assert verify_manifest(tmp_path, expected) == [
        "missing: b/x.md",
        "unexpected: new.md",
        "modified: a.md",
    ]


def _tar(entries: list[tuple[str, str, bytes | str]]) -> bytes:
    buf = io.BytesIO()
    with tarfile.open(fileobj=buf, mode="w") as tar:
        for name, kind, payload in entries:
            info = tarfile.TarInfo(name)
            if kind == "file":
                assert isinstance(payload, bytes)
                info.size = len(payload)
                tar.addfile(info, io.BytesIO(payload))
            else:
                info.type = tarfile.SYMTYPE if kind == "sym" else tarfile.LNKTYPE
                info.linkname = str(payload)
                tar.addfile(info)
    return buf.getvalue()


def test_extract_docs_skips_unsafe_members(tmp_path: Path) -> None:
    dest = tmp_path / "out"
    dest.mkdir()
    archive = _tar(
        [
            ("docs/en/docs/../../evil.md", "file", b"x"),
            ("/docs/en/docs/abs.md", "file", b"x"),
            ("docs/en/docs/sym.md", "sym", "/etc/passwd"),
            ("docs/en/docs/hard.md", "hard", "docs/en/docs/tutorial/ok.md"),
            ("docs/en/docs/pic.png", "file", b"x"),
            ("docs/en/docs/tutorial/ok.md", "file", b"good"),
        ]
    )
    _extract_docs(archive, dest)
    written = sorted(p.relative_to(tmp_path).as_posix() for p in tmp_path.rglob("*") if p.is_file())
    assert written == ["out/tutorial/ok.md"]
    assert (dest / "tutorial" / "ok.md").read_bytes() == b"good"
