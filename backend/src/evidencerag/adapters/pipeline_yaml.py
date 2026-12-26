"""Load a pipeline config from YAML (PLT-2): strict, duplicate-key safe, order independent.

File shape: a top-level ``name:`` plus the flat config keys of ``domain.pipeline``. The result
is the normalized body, so key order, comments and spelled-out defaults do not change its hash.
"""

import re
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import yaml
from yaml.constructor import ConstructorError

from evidencerag.domain.pipeline import normalized_config_hash


class PipelineYamlError(ValueError):
    """The file is not a valid pipeline config. The message is safe to show the user."""


class _StrictLoader(yaml.SafeLoader):
    """SafeLoader that rejects duplicate/non-string keys and YAML 1.1 integer quirks."""

    def construct_mapping(self, node: yaml.MappingNode, deep: bool = False) -> dict[Any, Any]:
        seen: set[Any] = set()
        for key_node, _ in node.value:
            key = self.construct_object(key_node, deep=True)
            if not isinstance(key, str):
                raise ConstructorError(
                    None, None, f"config keys must be strings, got {key!r}", key_node.start_mark
                )
            if key in seen:
                raise ConstructorError(None, None, f"duplicate key {key!r}", key_node.start_mark)
            seen.add(key)
        return super().construct_mapping(node, deep=deep)


# Plain decimal integers only: 010 (octal), 1:20 (base 60), 2_000 and 0x10 stay strings, which
# the type check then rejects. Copy the implicit resolvers so SafeLoader itself is untouched.
_StrictLoader.yaml_implicit_resolvers = {
    ch: [(tag, rx) for tag, rx in rules if tag != "tag:yaml.org,2002:int"]
    for ch, rules in yaml.SafeLoader.yaml_implicit_resolvers.items()
}
_StrictLoader.add_implicit_resolver(
    "tag:yaml.org,2002:int", re.compile(r"^[-+]?(?:0|[1-9][0-9]*)$"), list("-+0123456789")
)


@dataclass(frozen=True, slots=True, kw_only=True)
class NamedPipelineConfig:
    name: str
    body: dict[str, Any]  # normalized
    config_hash: str


def parse_pipeline_yaml(text: str, source: str = "config") -> NamedPipelineConfig:
    try:
        raw = yaml.load(text, Loader=_StrictLoader)  # noqa: S506  (SafeLoader subclass)
    except yaml.YAMLError as exc:
        raise PipelineYamlError(f"{source}: invalid YAML: {exc}") from exc
    if not isinstance(raw, dict):
        raise PipelineYamlError(f"{source}: expected a mapping of config keys")
    name = raw.pop("name", None)
    if not isinstance(name, str) or not name.strip():
        raise PipelineYamlError(f"{source}: top-level `name` must be a non-empty string")
    name = name.strip()
    if "/" in name or name.lower().endswith((".yaml", ".yml")):
        raise PipelineYamlError(
            f"{source}: `name` must not contain '/' or end in .yaml/.yml (it could be taken "
            "for a file path)"
        )
    try:
        body, config_hash = normalized_config_hash(raw)
    except ValueError as exc:
        raise PipelineYamlError(f"{source}: {exc}") from exc
    return NamedPipelineConfig(name=name, body=body, config_hash=config_hash)


def load_pipeline_yaml(path: Path) -> NamedPipelineConfig:
    try:
        text = path.read_text(encoding="utf-8")
    except (OSError, UnicodeDecodeError) as exc:
        raise PipelineYamlError(f"{path}: cannot read file: {exc}") from exc
    return parse_pipeline_yaml(text, str(path))
