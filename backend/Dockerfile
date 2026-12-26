# syntax=docker/dockerfile:1
ARG WITH_MODEL=false
FROM ghcr.io/astral-sh/uv:python3.12-bookworm-slim AS deps
ARG WITH_MODEL
ENV UV_COMPILE_BYTECODE=1 UV_LINK_MODE=copy
WORKDIR /app
COPY pyproject.toml uv.lock README.md ./
RUN --mount=type=cache,target=/root/.cache/uv \
    if [ "$WITH_MODEL" = "true" ]; then EXTRA="--extra model"; else EXTRA=""; fi; \
    uv sync --frozen --no-dev --no-install-project $EXTRA

# Bake the pinned models (ADR-0026/0038). This layer depends only on the dependency layer and the
# stdlib-only pins file, so source changes never re-download. Only hub/ is kept (no xet/ or logs).
FROM deps AS models
ARG WITH_MODEL
COPY src/evidencerag/model_pins.py /pins/evidencerag/model_pins.py
RUN --mount=type=cache,target=/xet \
    mkdir -p /hf/hub; \
    if [ "$WITH_MODEL" = "true" ]; then \
      HF_HOME=/work HF_XET_CACHE=/xet PYTHONPATH=/pins \
        /app/.venv/bin/python -m evidencerag.model_pins prefetch \
      && cp -a /work/hub/. /hf/hub/; \
    fi

FROM deps AS build
COPY src ./src
RUN --mount=type=cache,target=/root/.cache/uv \
    if [ "$WITH_MODEL" = "true" ]; then EXTRA="--extra model"; else EXTRA=""; fi; \
    uv sync --frozen --no-dev --no-editable $EXTRA

FROM python:3.12-slim-bookworm AS runtime-base
ARG WITH_MODEL
RUN useradd --create-home --uid 10001 app
# pdftotext reads Bangla PDFs; it is run as a separate program (ADR-0054).
RUN apt-get update \
    && apt-get install -y --no-install-recommends poppler-utils \
    && rm -rf /var/lib/apt/lists/*
COPY --from=build /app/.venv /app/.venv
ENV PATH="/app/.venv/bin:$PATH" PYTHONUNBUFFERED=1 HF_HOME=/home/app/.cache/huggingface
# Fake embedder unless the image was built with the model extra; env_file/environment can override.
RUN if [ "$WITH_MODEL" = "true" ]; then echo e5 > /etc/embedder; else echo fake > /etc/embedder; fi
# Baked models (empty dir when WITH_MODEL=false), readable by the non-root user.
COPY --from=models --chown=app:app /hf /home/app/.cache/huggingface

# Offline at runtime only when the models were baked in (no hub calls, no unpinned downloads).
FROM runtime-base AS runtime-model-true
ENV HF_HUB_OFFLINE=1 TRANSFORMERS_OFFLINE=1

FROM runtime-base AS runtime-model-false

FROM runtime-model-${WITH_MODEL}
USER app
WORKDIR /home/app
EXPOSE 8000
# ONE worker: the in-memory SSE event log needs a single process (ADR-0031).
# The graceful timeout cancels open requests (a long parse, SSE streams) so that the container
# stops inside Docker's 10 s grace (ADR-0051).
CMD ["sh", "-c", "export EVIDENCERAG_EMBEDDER=${EVIDENCERAG_EMBEDDER:-$(cat /etc/embedder)}; evidencerag migrate && exec uvicorn evidencerag.interfaces.api.app:create_app --factory --host 0.0.0.0 --port 8000 --workers 1 --timeout-graceful-shutdown 3"]
