FROM python:3.12-slim-bookworm AS backend

WORKDIR /app
ENV PYTHONUNBUFFERED=1
ENV PYTHONUTF8=1
ENV UV_PROJECT_ENVIRONMENT=/.venv
ENV PATH="/.venv/bin:$PATH"
ENV UV_CACHE_DIR=/tmp/uv-cache
ENV OPENSSL_armcap=0
ENV OMP_NUM_THREADS=2
ENV MKL_NUM_THREADS=2
ENV TOKENIZERS_PARALLELISM=false
ENV TRIALMATCH_SERVE_UI=false

RUN pip install --no-cache-dir uv==0.13.1
COPY docker/rag-api/pyproject.toml docker/rag-api/uv.lock ./
RUN uv sync --frozen --no-dev --no-cache

RUN useradd --create-home --uid 1000 app \
    && mkdir -p /app/artifacts /tmp/uv-cache \
    && chown -R app:app /app /tmp/uv-cache
COPY --chown=app:app cloud/__init__.py cloud/tasks.py cloud/release.py ./cloud/
COPY --chown=app:app services/rag_workflow/__init__.py services/rag_workflow/api.py services/rag_workflow/cli.py \
    services/rag_workflow/config.py services/rag_workflow/data.py services/rag_workflow/embedding_providers.py \
    services/rag_workflow/encoders.py services/rag_workflow/evidence_rules.py services/rag_workflow/index.py \
    services/rag_workflow/index_switching.py services/rag_workflow/index_versions.py services/rag_workflow/judge.py \
    services/rag_workflow/observability.py services/rag_workflow/providers.py services/rag_workflow/readiness.py \
    services/rag_workflow/retrieve.py services/rag_workflow/rules.py services/rag_workflow/schemas.py \
    services/rag_workflow/workflow.py services/rag_workflow/refinements.py \
    services/rag_workflow/jobs.py services/rag_workflow/worker.py ./services/rag_workflow/
COPY --chown=app:app services/rag_workflow/prompts/ ./services/rag_workflow/prompts/
COPY --chown=app:app services/frontend/__init__.py services/frontend/app.py ./services/frontend/

USER app
CMD ["python", "-m", "uvicorn", "services.frontend.app:app", "--host", "0.0.0.0", "--port", "8080"]

# Tests have their own image; development tools stay out of the runtime image.
FROM backend AS test
USER root
RUN uv sync --frozen --no-cache
USER app

# Keep the existing single-service Cloud Run deployment compatible.
FROM backend AS standalone
COPY --chown=app:app services/frontend/static/ ./services/frontend/static/
ENV TRIALMATCH_SERVE_UI=true

FROM backend AS runtime
