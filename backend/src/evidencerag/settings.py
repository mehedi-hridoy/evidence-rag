from typing import Literal

from pydantic import SecretStr
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_prefix="EVIDENCERAG_", env_file=".env")

    database_url: str = "postgresql://evidencerag:evidencerag@localhost:5432/evidencerag"
    db_timeout_s: float = 2.0

    # Upload limits (ING-1, #15).
    max_file_bytes: int = 2 * 1024 * 1024
    max_files_per_request: int = 200
    max_request_bytes: int = 16 * 1024 * 1024

    # LLM (PLT-1, ADR-0032 §8). Default is the deterministic fake: no API key needed.
    llm_provider: Literal["fake", "openai"] = "fake"
    llm_fake_delay_s: float = 0.02
    llm_base_url: str = "https://api.openai.com/v1"
    llm_api_key: SecretStr = SecretStr("")
    llm_first_token_timeout_s: float = 30.0
    llm_price_in_per_mtok: float | None = None
    llm_price_out_per_mtok: float | None = None
    llm_model: str = "gpt-4o-mini"
