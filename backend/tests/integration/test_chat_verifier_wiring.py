"""The chat verifier must not share the evaluation replay cache (PRD §6)."""

from fastapi.testclient import TestClient

from evidencerag.adapters.llm.cache import CachedLLMClient
from evidencerag.adapters.llm.openai_compat import OpenAICompatClient
from evidencerag.adapters.verifiers.llm_verifier import LlmVerifier
from evidencerag.interfaces.api.app import create_app
from evidencerag.settings import Settings


def test_chat_verifier_llm_is_not_the_cached_client(migrated_db_url: str) -> None:
    settings = Settings(
        database_url=migrated_db_url,
        embedder="fake",
        llm_provider="openai",
        llm_api_key="x",
        llm_base_url="http://127.0.0.1:1/v1",
        verifier="llm",
    )
    with TestClient(create_app(settings)) as client:
        state = client.app.state  # type: ignore[attr-defined]
        verifier = state.engine_deps.verifier
        assert isinstance(verifier, LlmVerifier)
        assert isinstance(state.cached_llm, CachedLLMClient)  # the replay cache exists...
        assert not isinstance(verifier._llm, CachedLLMClient)  # ...but chat does not use it
        assert verifier._llm is state.llm  # the client chat generation uses
        assert isinstance(verifier._llm, OpenAICompatClient)
