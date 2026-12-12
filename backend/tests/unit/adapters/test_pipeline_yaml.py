"""PLT-2: strict YAML pipeline config and its stable hash."""

from pathlib import Path

import pytest
from typer.testing import CliRunner

from evidencerag.adapters.pipeline_yaml import (
    PipelineYamlError,
    load_pipeline_yaml,
    parse_pipeline_yaml,
)
from evidencerag.domain.canonical import pipeline_config_hash
from evidencerag.domain.pipeline import (
    DEFAULTS,
    ChatConfig,
    normalize_pipeline_config,
    normalized_config_hash,
)
from evidencerag.interfaces.cli import app

BASELINE = Path(__file__).parents[4] / "configs" / "baseline.yaml"
CLI = CliRunner(env={"NO_COLOR": "1", "TERM": "dumb", "COLUMNS": "200"})


def test_hash_ignores_key_order_comments_and_formatting() -> None:
    a = parse_pipeline_yaml("name: x\nretrieval_k: 5\nbudget_tokens: 100\n")
    b = parse_pipeline_yaml(
        "# comment\nbudget_tokens:   100   # tail\n\nname: 'x'\nretrieval_k: 5\n"
    )
    flow = parse_pipeline_yaml("{budget_tokens: 100, retrieval_k: 5, name: x}")
    assert a.config_hash == b.config_hash == flow.config_hash
    assert a.body == b.body


def test_explicit_defaults_hash_like_omitted() -> None:
    omitted = parse_pipeline_yaml("name: x\n")
    explicit = parse_pipeline_yaml(
        "name: x\n" + "".join(f"{k}: {v}\n" for k, v in DEFAULTS.items())
    )
    assert omitted.config_hash == explicit.config_hash == normalized_config_hash({})[1]
    assert normalized_config_hash({"temperature": 0})[1] == normalized_config_hash({})[1]


def test_different_values_give_different_hash() -> None:
    assert (
        parse_pipeline_yaml("name: x\nretrieval_k: 5\n").config_hash
        != parse_pipeline_yaml("name: x\nretrieval_k: 6\n").config_hash
    )


def test_name_is_not_part_of_the_hash_or_body() -> None:
    a = parse_pipeline_yaml("name: a\n")
    b = parse_pipeline_yaml("name: b\n")
    assert a.config_hash == b.config_hash and "name" not in a.body


@pytest.mark.parametrize(
    ("text", "message"),
    [
        ("name: x\nbogus: 1\n", "unknown config keys: bogus"),
        ("name: x\nretrieval_k: '5'\n", "retrieval_k must be an integer"),
        ("name: x\nretrieval_k: 0\n", "retrieval_k"),
        ("name: x\nretrieval_k: true\n", "retrieval_k"),
        ("name: x\ntemperature: .nan\n", "temperature"),
        ("name: x\nretrieval_k: 1\nretrieval_k: 2\n", "duplicate key 'retrieval_k'"),
        ("name: x\nname: y\n", "duplicate key 'name'"),
        ("- a\n- b\n", "expected a mapping"),
        ("just a string", "expected a mapping"),
        ("", "expected a mapping"),
        ("retrieval_k: 5\n", "`name`"),
        ("name: 5\n", "`name`"),
        ("name: x\n1: 2\n", "keys must be strings"),
        ("name: [unclosed\n", "invalid YAML"),
        ("name: !!python/object/apply:os.system [ls]\n", "invalid YAML"),
    ],
)
def test_strict_rejections(text: str, message: str) -> None:
    with pytest.raises(PipelineYamlError, match=message):
        parse_pipeline_yaml(text)


def test_unreadable_file_is_a_clean_error(tmp_path: Path) -> None:
    with pytest.raises(PipelineYamlError, match="cannot read"):
        load_pipeline_yaml(tmp_path / "missing.yaml")


def test_baseline_file_is_the_default_config() -> None:
    cfg = load_pipeline_yaml(BASELINE)
    assert cfg.name == "baseline"
    assert (cfg.body["retrieval_k"], cfg.body["budget_tokens"]) == (20, 2000)
    assert cfg.config_hash == normalized_config_hash({})[1]


def test_chat_config_uses_the_same_parser() -> None:
    body = normalized_config_hash({"model": "m", "retrieval_k": 3})[0]
    chat = ChatConfig.from_body(body, "h")
    assert chat.retrieval_k == 3 and chat.to_body() == body
    with pytest.raises(ValueError, match="model"):
        ChatConfig.from_body({}, "h")  # chat needs a model; retrieval-only runs do not


def test_config_show_prints_body_and_hash(tmp_path: Path) -> None:
    f = tmp_path / "c.yaml"
    f.write_text("name: shown\nretrieval_k: 7\n")
    out = CLI.invoke(app, ["config", "show", str(f)])
    assert out.exit_code == 0, out.output
    assert "name: shown" in out.output and '"retrieval_k": 7' in out.output
    assert parse_pipeline_yaml(f.read_text()).config_hash in out.output


def test_config_show_rejects_bad_file(tmp_path: Path) -> None:
    f = tmp_path / "c.yaml"
    f.write_text("name: x\nnope: 1\n")
    out = CLI.invoke(app, ["config", "show", str(f)])
    assert out.exit_code == 1 and "unknown config keys: nope" in out.output
    assert "Traceback" not in out.output


@pytest.mark.parametrize("value", ["010", "1:20", "2_000", "0x10", "1e3", "1.5"])
def test_yaml_1_1_integer_quirks_are_rejected(value: str) -> None:
    with pytest.raises(PipelineYamlError, match="retrieval_k"):
        parse_pipeline_yaml(f"name: x\nretrieval_k: {value}\n")


def test_plain_and_signed_decimal_integers_are_accepted() -> None:
    assert parse_pipeline_yaml("name: x\nretrieval_k: +7\n").body["retrieval_k"] == 7


@pytest.mark.parametrize("name", ["a/b", "x.yaml", "X.YML"])
def test_name_that_looks_like_a_path_is_rejected(name: str) -> None:
    with pytest.raises(PipelineYamlError, match="`name`"):
        parse_pipeline_yaml(f"name: '{name}'\n")


@pytest.mark.parametrize(
    "body",
    [
        {},
        {"model": "m"},
        {"retrieval_k": 3, "temperature": 1},
        {"model": "m", **DEFAULTS},
        {"temperature": 0, "budget_tokens": 10},
    ],
)
def test_normalization_is_idempotent(body: dict[str, object]) -> None:
    once = normalize_pipeline_config(body)
    assert normalize_pipeline_config(once) == once
    assert normalized_config_hash(once) == (once, normalized_config_hash(body)[1])


def test_chat_default_hash_is_pinned() -> None:
    body = {"model": "some-model", "retriever": "vector", **DEFAULTS}  # ADR-0035 added retriever
    assert pipeline_config_hash(body) == normalized_config_hash(body)[1]


def test_chunker_block_accepted_and_normalized() -> None:
    cfg = parse_pipeline_yaml("name: s\nchunker:\n  name: structure\n  chunk_tokens: 128\n")
    assert cfg.body["chunker"] == {"name": "structure", "chunk_tokens": 128, "overlap_tokens": 32}
    plain = parse_pipeline_yaml("name: s\n")
    assert "chunker" not in plain.body
    assert plain.config_hash != cfg.config_hash


@pytest.mark.parametrize(
    "block",
    [
        "chunker: structure",
        "chunker: {name: bogus}",
        "chunker: {chunk_tokens: 10}",
        "chunker: {name: fixed, extra: 1}",
        "chunker: {name: fixed, chunk_tokens: 10, overlap_tokens: 10}",
        "chunker: {name: fixed, chunk_tokens: 501}",
        "chunker: {name: fixed, chunk_tokens: true}",
    ],
)
def test_chunker_block_rejected(block: str) -> None:
    with pytest.raises(PipelineYamlError):
        parse_pipeline_yaml(f"name: s\n{block}\n")
