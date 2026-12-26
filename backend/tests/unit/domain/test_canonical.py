import pytest

from evidencerag.domain.canonical import canonical_json, pipeline_config_hash, sha256_hex


def test_key_order_does_not_change_bytes() -> None:
    assert canonical_json({"b": 1, "a": [1, 2]}) == canonical_json({"a": [1, 2], "b": 1})


def test_unicode_not_escaped_and_no_whitespace() -> None:
    assert canonical_json({"b": 1, "a": "é"}) == '{"a":"é","b":1}'.encode()


def test_negative_zero_and_int_valued_floats_normalised_recursively() -> None:
    assert canonical_json({"w": -0.0}) == canonical_json({"w": 0.0}) == b'{"w":0}'
    assert canonical_json({"a": [{"x": 2.0}]}) == canonical_json({"a": [{"x": 2}]})
    assert canonical_json({"x": 0.5}) == b'{"x":0.5}'
    assert canonical_json({"x": True}) == b'{"x":true}'


@pytest.mark.parametrize("bad", [float("nan"), float("inf")])
def test_nan_inf_rejected(bad: float) -> None:
    with pytest.raises(ValueError):
        canonical_json({"x": bad})


def test_sha256_hex_known_value() -> None:
    assert sha256_hex(b"") == "e3b0c44298fc1c149afbf4c8996fb92427ae41e4649b934ca495991b7852b855"


def test_pipeline_config_hash_is_prefixed_and_key_order_independent() -> None:
    body = {"k": 5, "name": "x"}
    assert pipeline_config_hash(body) == pipeline_config_hash({"name": "x", "k": 5})
    assert pipeline_config_hash(body) != sha256_hex(canonical_json(body))
