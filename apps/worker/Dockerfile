# syntax=docker/dockerfile:1.7

FROM python:3.12-slim-bookworm AS builder

COPY --from=ghcr.io/astral-sh/uv:0.14.0@sha256:63f073253f2826c7776cfd6072c08003422c4ada0ed87c7edc734ad2358f2c7f /uv /usr/local/bin/uv

WORKDIR /app
COPY pyproject.toml uv.lock ./
RUN uv sync --frozen --no-dev --no-install-project

FROM python:3.12-slim-bookworm AS runtime

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PATH="/app/.venv/bin:$PATH"

RUN apt-get update && apt-get install -y --no-install-recommends ffmpeg=7:5.1.* && rm -rf /var/lib/apt/lists/* && ffmpeg -version | head -n 1

RUN addgroup --system --gid 10001 comixlab \
    && adduser --system --uid 10001 --ingroup comixlab --no-create-home comixlab

WORKDIR /app
COPY --from=builder --chown=comixlab:comixlab /app/.venv /app/.venv
COPY --chown=comixlab:comixlab apps/__init__.py /app/apps/__init__.py
COPY --chown=comixlab:comixlab apps/worker /app/apps/worker
COPY --chown=comixlab:comixlab packages /app/packages

USER comixlab

CMD ["python", "-m", "apps.worker.main"]
