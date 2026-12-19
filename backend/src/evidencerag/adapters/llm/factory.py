"""One place that builds the LLM clients and the replay-cache namespace (chat app and eval CLI)."""

from dataclasses import dataclass

from evidencerag.adapters.llm.cache import CachedLLMClient
from evidencerag.adapters.llm.fake import FakeLLMClient
from evidencerag.adapters.llm.openai_compat import OpenAICompatClient
from evidencerag.adapters.storage.db import Pool
from evidencerag.adapters.storage.llm_cache import PgLLMCacheStore
from evidencerag.core.llm import LLMClient
from evidencerag.settings import Settings


@dataclass(frozen=True, slots=True, kw_only=True)
class LlmClients:
    raw: LLMClient  # what chat uses: never the replay cache
    cached: LLMClient  # CachedLLMClient (the fake itself when ``cache_fake`` is off)
    http: OpenAICompatClient | None  # to ``aclose()`` at shutdown


def make_llm_clients(settings: Settings, pool: Pool, *, cache_fake: bool = False) -> LlmClients:
    """``provider=openai``: the HTTP client plus a cache keyed on ``openai:<runtime id>``
    (ADR-0041 §3). Otherwise the fake LLM, cached under ``fake`` only when ``cache_fake``
    (evaluation runs need it for replay; chat does not)."""
    if settings.llm_provider == "openai":
        price = None
        if settings.llm_price_in_per_mtok is not None and (
            settings.llm_price_out_per_mtok is not None
        ):
            price = (settings.llm_price_in_per_mtok, settings.llm_price_out_per_mtok)
        http = OpenAICompatClient(
            settings.llm_base_url,
            settings.llm_api_key.get_secret_value(),
            first_token_timeout_s=settings.llm_first_token_timeout_s,
            price_per_mtok=price,
            reasoning_effort=settings.llm_reasoning_effort,
        )
        cached = CachedLLMClient(
            http,
            PgLLMCacheStore(pool),
            namespace=f"openai:{settings.llm_runtime_id or settings.llm_base_url}",
            reasoning_effort=settings.llm_reasoning_effort,
        )
        return LlmClients(raw=http, cached=cached, http=http)
    fake = FakeLLMClient(delay_s=settings.llm_fake_delay_s)
    cached_fake: LLMClient = (
        CachedLLMClient(fake, PgLLMCacheStore(pool), namespace="fake") if cache_fake else fake
    )
    return LlmClients(raw=fake, cached=cached_fake, http=None)
