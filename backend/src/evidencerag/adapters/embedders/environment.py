"""Library versions that can move embedding bits; recorded in index-build metadata (ADR-0027)."""

from importlib import metadata

_PACKAGES = ("torch", "transformers", "sentence-transformers", "numpy", "tokenizers")


def library_versions() -> dict[str, str]:
    out: dict[str, str] = {}
    for name in _PACKAGES:
        try:
            out[name] = metadata.version(name)
        except metadata.PackageNotFoundError:
            out[name] = "not-installed"
    return out
