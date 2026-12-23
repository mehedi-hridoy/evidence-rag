"""The upload limits live in three places: API settings, the web app and the reverse proxy."""

import re
from pathlib import Path

from evidencerag.settings import Settings

ROOT = Path(__file__).resolve().parents[3]
UNITS = {"MB": 1000**2, "MiB": 1024**2}


def _web_constant(name: str) -> int:
    source = (ROOT / "web" / "lib" / "files.ts").read_text()
    match = re.search(rf"export const {name} = ([\d *]+);", source)
    assert match, f"{name} not found"
    value = 1
    for factor in match.group(1).split("*"):
        value *= int(factor)
    return value


def _caddy_max_size() -> int:
    match = re.search(r"max_size (\d+)(MB|MiB)\b", (ROOT / "deploy" / "Caddyfile").read_text())
    assert match, "request_body max_size not found"
    return int(match.group(1)) * UNITS[match.group(2)]


def test_file_and_request_limits_agree() -> None:
    settings = Settings(_env_file=None)
    assert settings.max_file_bytes == 20 * 1024 * 1024
    assert _web_constant("MAX_FILE_BYTES") == settings.max_file_bytes
    assert _web_constant("MAX_REQUEST_BYTES") == settings.max_request_bytes
    assert _web_constant("MAX_FILES") == settings.max_files_per_request
    # A file at the limit fits in one request, and the proxy never refuses what the API accepts.
    assert settings.max_request_bytes - settings.max_file_bytes >= 512 * 1024
    assert _caddy_max_size() >= settings.max_request_bytes
