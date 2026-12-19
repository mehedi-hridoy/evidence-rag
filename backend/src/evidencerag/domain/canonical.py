"""Canonical JSON and hashing (ADR-0027 §1, shared with ADR-0028)."""

import hashlib
import json
from collections.abc import Mapping
from typing import Any


def _normalise(value: Any) -> Any:
    """Make the value independent of how JSONB spells numbers (ADR-0028 §3).

    JSONB stores -0.0 as 0.0 and returns 1e+20 as an integer, so int-valued floats become ints
    (this also maps -0.0 to 0). Booleans are left alone.
    """
    if isinstance(value, float):
        return int(value) if value.is_integer() else value
    if isinstance(value, Mapping):
        return {k: _normalise(v) for k, v in value.items()}
    if isinstance(value, list | tuple):
        return [_normalise(v) for v in value]
    return value


def canonical_json(obj: Any) -> bytes:
    """Sorted keys, no whitespace, UTF-8, no NaN/Inf: equal values give equal bytes.

    -0.0 and int-valued floats are normalised first, recursively.
    """
    return json.dumps(
        _normalise(obj), sort_keys=True, separators=(",", ":"), ensure_ascii=False, allow_nan=False
    ).encode("utf-8")


def sha256_hex(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def pipeline_config_hash(body: dict[str, Any]) -> str:
    """Hash of a pipeline config body. Distinct from ``index_builds.config_hash`` (ADR-0028)."""
    return sha256_hex(canonical_json({"kind": "pipeline-config", "v": 1, "body": body}))
