# syntax=docker/dockerfile:1
FROM ghcr.io/astral-sh/uv:python3.12-bookworm-slim AS build
ARG WITH_MODEL=false
ENV UV_COMPILE_BYTECODE=1 UV_LINK_MODE=copy
WORKDIR /app
COPY pyproject.toml uv.lock README.md ./
COPY src ./src
RUN --mount=type=cache,target=/root/.cache/uv \
    if [ "$WITH_MODEL" = "true" ]; then EXTRA="--extra model"; else EXTRA=""; fi; \
    uv sync --frozen --no-dev --no-editable $EXTRA

FROM python:3.12-slim-bookworm
ARG WITH_MODEL=false
RUN useradd --create-home --uid 10001 app
COPY --from=build /app/.venv /app/.venv
ENV PATH="/app/.venv/bin:$PATH" PYTHONUNBUFFERED=1 HF_HOME=/home/app/.cache/huggingface
# Fake embedder unless the image was built with the model extra; env_file/environment can override.
RUN if [ "$WITH_MODEL" = "true" ]; then echo e5 > /etc/embedder; else echo fake > /etc/embedder; fi
USER app
WORKDIR /home/app
RUN mkdir -p /home/app/.cache/huggingface
EXPOSE 8000
# ONE worker: the in-memory SSE event log needs a single process (ADR-0031).
CMD ["sh", "-c", "export EVIDENCERAG_EMBEDDER=${EVIDENCERAG_EMBEDDER:-$(cat /etc/embedder)}; evidencerag migrate && exec uvicorn evidencerag.interfaces.api.app:create_app --factory --host 0.0.0.0 --port 8000 --workers 1"]
