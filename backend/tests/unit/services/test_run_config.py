import pytest

from evidencerag.domain.pipeline import RetrievalConfig
from evidencerag.services.errors import InvalidPipelineConfig
from evidencerag.services.runs import parse_retrieval_config


def test_defaults_match_chat() -> None:
    assert parse_retrieval_config({}).retrieval == RetrievalConfig(
        retriever="vector", k=20, budget_tokens=2000
    )


def test_full_chat_key_set_is_accepted() -> None:
    body = {
        "model": "m",
        "retrieval_k": 7,
        "budget_tokens": 900,
        "history_max_turns": 2,
        "history_max_tokens": 100,
        "max_output_tokens": 50,
        "temperature": 0.5,
    }
    assert parse_retrieval_config(body).retrieval == RetrievalConfig(
        retriever="vector", k=7, budget_tokens=900
    )


@pytest.mark.parametrize(
    "body",
    [
        {"retrieval": {"k": 3}},
        {"retrieval_k": 20, "extra": 1},
        {"retrieval_k": 0},
        {"retrieval_k": True},
        {"retrieval_k": 1.5},
        {"budget_tokens": -1},
        {"history_max_turns": 0},
        {"temperature": 3},
        {"model": " "},
    ],
)
def test_invalid_config(body: dict[str, object]) -> None:
    with pytest.raises(InvalidPipelineConfig):
        parse_retrieval_config(body)
