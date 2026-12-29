# syntax=docker/dockerfile:1.7

FROM python:3.12-slim-bookworm AS builder

COPY --from=ghcr.io/astral-sh/uv:0.14.0@sha256:63f073253f2826c7776cfd6072c08003422c4ada0ed87c7edc734ad2358f2c7f /uv /usr/local/bin/uv

WORKDIR /app
COPY pyproject.toml uv.lock ./
RUN uv sync --frozen --no-dev --no-install-project

FROM python:3.12-slim-bookworm AS runtime

# COMIXLAB_EXPORTER_BACKEND mirrors apps/worker/Dockerfile.render (export fingerprint, ADR-0020).
ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    COMIXLAB_EXPORTER_BACKEND=playwright \
    PATH="/app/.venv/bin:$PATH"

RUN addgroup --system --gid 10001 comixlab \
    && adduser --system --uid 10001 --ingroup comixlab --no-create-home comixlab

WORKDIR /app
COPY --from=builder --chown=comixlab:comixlab /app/.venv /app/.venv
COPY --chown=comixlab:comixlab apps/__init__.py /app/apps/__init__.py
COPY --chown=comixlab:comixlab apps/api /app/apps/api
COPY --chown=comixlab:comixlab packages /app/packages
COPY --chown=comixlab:comixlab alembic.ini /app/alembic.ini

USER comixlab
EXPOSE 8000

CMD ["uvicorn", "apps.api.main:app", "--host", "0.0.0.0", "--port", "8000", "--no-access-log"]
