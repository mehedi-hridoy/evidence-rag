import pytest

from evidencerag.domain.answer import LLM_SEED, attempt_seed
from evidencerag.settings import Settings


def test_effort_default_is_none_string() -> None:
    assert Settings(_env_file=None).llm_reasoning_effort == "none"  # type: ignore[call-arg]


@pytest.mark.parametrize("raw", ["", "  ", "null"])
def test_blank_effort_env_disables_the_field(monkeypatch: pytest.MonkeyPatch, raw: str) -> None:
    monkeypatch.setenv("EVIDENCERAG_LLM_REASONING_EFFORT", raw)
    assert Settings(_env_file=None).llm_reasoning_effort is None  # type: ignore[call-arg]


def test_explicit_effort_is_kept(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("EVIDENCERAG_LLM_REASONING_EFFORT", "low")
    assert Settings(_env_file=None).llm_reasoning_effort == "low"  # type: ignore[call-arg]


def test_attempt_seeds_differ_and_first_is_llm_seed() -> None:
    assert attempt_seed(0) == LLM_SEED
    assert len({attempt_seed(i) for i in range(5)}) == 5
