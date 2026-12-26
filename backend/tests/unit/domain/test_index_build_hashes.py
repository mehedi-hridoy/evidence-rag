from dataclasses import replace

from fakes import fake_chunker

from evidencerag.domain.index_build import EmbedderIdentity, config_hash, doc_set_hash

EMB = EmbedderIdentity(
    model="m",
    revision="r",
    query_prefix="query: ",
    passage_prefix="passage: ",
    max_seq_length=512,
    dim=384,
)


def test_doc_set_hash_order_independent_and_sensitive() -> None:
    a, b = ("a" * 64, "p1"), ("b" * 64, "p1")
    assert doc_set_hash([a, b]) == doc_set_hash([b, a])
    assert doc_set_hash([a, b]) != doc_set_hash([a, ("b" * 64, "p2")])
    assert doc_set_hash([a, b]) != doc_set_hash([a, ("c" * 64, "p1")])


def test_config_hash_changes_with_each_input() -> None:
    base = config_hash(fake_chunker(10, "v1"), EMB)
    assert base == config_hash(fake_chunker(10, "v1"), EMB)
    assert base != config_hash(fake_chunker(11, "v1"), EMB)  # chunker param
    assert base != config_hash(fake_chunker(10, "v2"), EMB)  # chunker VERSION
    assert base != config_hash(fake_chunker(10, "v1"), replace(EMB, revision="r2"))
    assert base != config_hash(fake_chunker(10, "v1"), replace(EMB, passage_prefix="p: "))


def test_hash_golden_values() -> None:
    # Pinned, derived with sha256sum over the hand-written canonical JSON (ADR-0027).
    assert (
        doc_set_hash([("a" * 64, "p1")])
        == "5c71cbb2f0f8f8d8877a2b900e2c232fbca084f843c55244f343dc095f2ecb90"
    )
    assert (
        config_hash(fake_chunker(10, "v1"), EMB)
        == "08291df59ff2c51479a268aaba57de193162668ec069ccee165070e6f1db6681"
    )
