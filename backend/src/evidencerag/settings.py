from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_prefix="EVIDENCERAG_", env_file=".env")

    database_url: str = "postgresql://evidencerag:evidencerag@localhost:5432/evidencerag"
    db_timeout_s: float = 2.0

    # Upload limits (ING-1, #15).
    max_file_bytes: int = 2 * 1024 * 1024
    max_files_per_request: int = 200
    max_request_bytes: int = 16 * 1024 * 1024
