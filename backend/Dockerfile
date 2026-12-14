# syntax=docker/dockerfile:1
ARG WITH_MODEL=false
FROM ghcr.io/astral-sh/uv:python3.12-bookworm-slim AS build
ARG WITH_MODEL
ENV UV_COMPILE_BYTECODE=1 UV_LINK_MODE=copy
WORKDIR /app
COPY pyproject.toml uv.lock README.md ./
COPY src ./src
RUN --mount=type=cache,target=/root/.cache/uv \
    if [ "$WITH_MODEL" = "true" ]; then EXTRA="--extra model"; else EXTRA=""; fi; \
    uv sync --frozen --no-dev --no-editable $EXTRA

# Bake the pinned models (e5, reranker, NLI; ADR-0026/0038). IDs and revisions live in the adapter
# constants; the allow-list (safetensors only, no ONNX/.bin) lives in evidencerag.adapters.model_cache.
RUN --mount=type=cache,target=/root/.cache/huggingface/xet \
    if [ "$WITH_MODEL" = "true" ]; then \
      HF_HOME=/hf /app/.venv/bin/python -m evidencerag.adapters.model_cache prefetch; \
    else mkdir -p /hf; fi

FROM python:3.12-slim-bookworm AS runtime-base
ARG WITH_MODEL
RUN useradd --create-home --uid 10001 app
COPY --from=build /app/.venv /app/.venv
ENV PATH="/app/.venv/bin:$PATH" PYTHONUNBUFFERED=1 HF_HOME=/home/app/.cache/huggingface
# Fake embedder unless the image was built with the model extra; env_file/environment can override.
RUN if [ "$WITH_MODEL" = "true" ]; then echo e5 > /etc/embedder; else echo fake > /etc/embedder; fi
# Baked models (empty dir when WITH_MODEL=false), readable by the non-root user.
COPY --from=build --chown=app:app /hf /home/app/.cache/huggingface

# Offline at runtime only when the models were baked in (no hub calls, no unpinned downloads).
FROM runtime-base AS runtime-model-true
ENV HF_HUB_OFFLINE=1 TRANSFORMERS_OFFLINE=1

FROM runtime-base AS runtime-model-false

FROM runtime-model-${WITH_MODEL}
USER app
WORKDIR /home/app
EXPOSE 8000
# ONE worker: the in-memory SSE event log needs a single process (ADR-0031).
CMD ["sh", "-c", "export EVIDENCERAG_EMBEDDER=${EVIDENCERAG_EMBEDDER:-$(cat /etc/embedder)}; evidencerag migrate && exec uvicorn evidencerag.interfaces.api.app:create_app --factory --host 0.0.0.0 --port 8000 --workers 1"]
