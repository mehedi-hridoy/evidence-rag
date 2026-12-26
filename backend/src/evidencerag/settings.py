from typing import Literal

from pydantic import Field, PositiveInt, SecretStr, field_validator, model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_prefix="EVIDENCERAG_",
        env_file=".env",
        hide_input_in_errors=True,  # errors must not print keys
    )

    database_url: str = "postgresql://evidencerag:evidencerag@localhost:5432/evidencerag"
    db_timeout_s: float = 2.0

    # Upload limits (ING-1, #15).
    max_file_bytes: int = 50 * 1024 * 1024
    max_files_per_request: int = 200
    # One file at the limit plus multipart overhead. deploy/Caddyfile and web/lib/files.ts must
    # agree (tests/unit/test_upload_limits.py).
    max_request_bytes: int = 51 * 1024 * 1024
    max_pdf_pages: int = 1200
    max_pdf_chars: int = 4 * 1024 * 1024  # characters of text; .md and .txt files too

    # LLM (PLT-1, ADR-0032 §8). Default is the deterministic fake: no API key needed.
    llm_provider: Literal["fake", "openai"] = "fake"
    llm_fake_delay_s: float = 0.02
    llm_base_url: str = "https://api.openai.com/v1"
    llm_api_key: SecretStr = SecretStr("")
    llm_first_token_timeout_s: float = 30.0
    # Thinking off for every role (ADR-0041 §2). None for providers that reject the field.
    llm_reasoning_effort: str | None = "none"
    # False for providers that reject ``seed``, such as Gemini (ADR-0067).
    llm_send_seed: bool = True
    # Cache namespace is f"{provider}:{llm_runtime_id}" (ADR-0041 §3), e.g. "ollama@0.40.22".
    # Empty falls back to the base URL.
    llm_runtime_id: str = ""

    @field_validator("llm_reasoning_effort", "llm_backup_reasoning_effort", mode="before")
    @classmethod
    def _blank_effort_is_unset(cls, v: object) -> object:
        # Env vars arrive as strings: "" (or "null") is how a deployment turns the field off.
        if isinstance(v, str) and v.strip().lower() in {"", "null"}:
            return None
        return v

    # A second provider for chat when the first is rate-limited or down (ADR-0066). All three or
    # none. Evaluation never uses it.
    llm_backup_base_url: str = ""
    llm_backup_api_key: SecretStr = SecretStr("")
    llm_backup_model: str = ""
    llm_backup_reasoning_effort: str | None = None  # None: the field is not sent

    @model_validator(mode="after")
    def _backup_is_complete(self) -> "Settings":
        given = [
            bool(self.llm_backup_base_url),
            bool(self.llm_backup_api_key.get_secret_value()),
            bool(self.llm_backup_model),
        ]
        if any(given) and not all(given):
            raise ValueError(
                "set all of EVIDENCERAG_LLM_BACKUP_BASE_URL, _API_KEY and _MODEL, or none"
            )
        return self

    llm_price_in_per_mtok: float | None = None
    llm_price_out_per_mtok: float | None = None
    # The LLM context window; history is trimmed to fit it (ADR-0047). 8192 matches
    # deploy/llm/models.lock; raise it for remote models.
    llm_num_ctx: int = Field(default=8192, gt=1024)
    llm_model: str = "gpt-4o-mini"
    # The default chat config (ADR-0053). Smaller values answer faster on CPU but recall less.
    # A change creates a new config row: existing conversations keep the one they started with.
    chat_budget_tokens: int = Field(default=2000, ge=256)
    chat_max_output_tokens: int = Field(default=600, ge=64)
    # Answer messages that are not about the files from the model's own knowledge (ADR-0065): below
    # this best similarity the model is asked first. Unset: all are searched. For e5: 0.86.
    general_below: float | None = Field(default=None, ge=0.0, le=1.0)
    # Load e5 and prime the LLM in the background after startup.
    warmup_enabled: bool = True

    @model_validator(mode="after")
    def _chat_tokens_fit_the_context_window(self) -> "Settings":
        if self.chat_budget_tokens + self.chat_max_output_tokens >= self.llm_num_ctx:
            raise ValueError(
                f"EVIDENCERAG_CHAT_BUDGET_TOKENS ({self.chat_budget_tokens}) plus "
                f"EVIDENCERAG_CHAT_MAX_OUTPUT_TOKENS ({self.chat_max_output_tokens}) must be "
                f"below EVIDENCERAG_LLM_NUM_CTX ({self.llm_num_ctx})"
            )
        return self

    # Index builds. e5 needs the `model` extra and fails at startup without it; tests and CI
    # set EVIDENCERAG_EMBEDDER=fake.
    # gemini (ADR-0067) sends document text and questions to Google; it needs the key below.
    embedder: Literal["e5", "gemini", "fake"] = "e5"
    embedder_api_key: SecretStr = SecretStr("")
    # Cross-encoder reranker (RET-4): needs the `model` extra; "fake" for tests and CI.
    reranker: Literal["cross_encoder", "fake"] = "cross_encoder"
    # Claim verifier (ANS-4). None follows the embedder: nli with e5, llm with gemini, else fake.
    # The local NLI model (nli-deberta-v3-xsmall) is English-only (ADR-0038); llm is the
    # multilingual option (one cached call per answer, logged in llm_calls).
    verifier: Literal["nli", "llm", "fake"] | None = None
    # Verifier for answers or contexts containing Bangla (ADR-0041 §8). None means mnli when the
    # models are installed (embedder=e5), llm with gemini, else fake. The English NLI never sees
    # Bangla.
    multilingual_verifier: Literal["mnli", "llm", "fake"] | None = None
    verifier_supported_threshold: float = Field(default=0.5, ge=0.0, le=1.0)
    verifier_misattributed_threshold: float = Field(default=0.5, ge=0.0, le=1.0)
    # The 10 s default fits nli/mnli (chat uses mnli, ADR-0041 §8), not the llm verifier, which
    # measured 16.7 s for 2 claims: raise it before using verifier=llm.
    verifier_timeout_s: float = 10.0
    max_concurrent_builds: int = Field(default=1, ge=1)  # per process; extra starts get 409
    build_shutdown_grace_s: float = 5.0
    chunk_tokens: int = 256
    chunk_overlap_tokens: int = 32

    # Browser origins allowed by CORS (Next.js dev server); env value is a JSON list.
    cors_origins: list[str] = ["http://localhost:3000", "http://127.0.0.1:3000"]

    db_pool_max: int = 10

    # Public demo (ADR-0069): private spaces for strangers. Startup refuses it with docs
    # exposed, rate limits off or no trusted proxy.
    demo: bool = False
    # Optional "Continue with Google" on the demo (ADR-0069 §8). Empty: no login. Public, and
    # no client secret is needed.
    google_client_id: str = ""
    # Daily limits (ADR-0069 §5) as [visitor, network, whole site], per Pacific day.
    demo_limit_questions: tuple[PositiveInt, PositiveInt, PositiveInt] = (20, 40, 150)
    demo_limit_passages: tuple[PositiveInt, PositiveInt, PositiveInt] = (170, 255, 540)
    demo_limit_files: tuple[PositiveInt, PositiveInt, PositiveInt] = (5, 10, 60)
    demo_limit_items: tuple[PositiveInt, PositiveInt, PositiveInt] = (40, 80, 1000)
    demo_questions_per_min: int = Field(default=5, ge=1)  # whole site
    # Uploads (ADR-0069 §6): one file at a time.
    demo_max_file_bytes: int = Field(default=5 * 1024 * 1024, ge=1)
    demo_max_pdf_pages: int = Field(default=40, ge=1)
    # A file that takes longer to read holds a reading lane for too long.
    demo_parse_timeout_s: float = Field(default=90.0, gt=0)
    demo_max_passages_per_file: int = Field(default=85, ge=1)
    demo_embed_batch: int = Field(default=20, ge=1)
    demo_embed_passages_per_min: int = Field(default=85, ge=1)
    # Ceiling of each file reader process, in every mode.
    parse_memory_mb: int = Field(default=1024, ge=64)

    # /docs, /redoc, /openapi.json. Prod sets EVIDENCERAG_EXPOSE_DOCS=false.
    expose_docs: bool = True

    # Launch access control (ADR-0037). Empty = auth off. Comma-separated list of keys.
    access_keys: SecretStr = SecretStr("")
    # CIDRs of reverse proxies whose X-Forwarded-For is honoured (JSON list in the env).
    trusted_proxies: list[str] = []
    rate_limit_enabled: bool = True
    rate_limit_messages_global_per_min: int = Field(default=60, ge=1)
    rate_limit_messages_per_min: int = Field(default=10, ge=1)
    rate_limit_uploads_per_min: int = Field(default=20, ge=1)
    rate_limit_builds_per_min: int = Field(default=5, ge=1)
    rate_limit_other_per_min: int = Field(default=120, ge=1)

    # Chat (ADR-0030..0032). Run ONE uvicorn worker (ADR-0031 §9).
    llm_total_timeout_s: float = 120.0
    eval_verify_timeout_s: float = 120.0  # ADR-0040 §6; per answer, the only default
    rewrite_timeout_s: float = 10.0  # follow-up query rewrite call (ADR-015)
    sse_heartbeat_s: float = 15.0
    generation_cancel_wait_s: float = 5.0
    generation_shutdown_grace_s: float = 5.0
    max_question_chars: int = 4000
    max_concurrent_generations: int = Field(default=8, ge=1)  # process-wide; over it: 503 busy
    # The local-runtime profile (timeouts 180/300 s, 2 generations, 6 messages/min globally) is
    # deploy/llm/local.env; the defaults above stay for the fake LLM and tests (ADR-0041 §8).
