# syntax=docker/dockerfile:1.7

FROM python:3.12-slim-bookworm AS builder

COPY --from=ghcr.io/astral-sh/uv:0.14.0@sha256:63f073253f2826c7776cfd6072c08003422c4ada0ed87c7edc734ad2358f2c7f /uv /usr/local/bin/uv

WORKDIR /app
COPY pyproject.toml uv.lock ./
RUN uv sync --frozen --no-dev --group media --no-install-project
ARG YUNET_COMMIT=f12e12798e8314f7c074a6656816c048dcc95b7a
ARG YUNET_SHA256=8f2383e4dd3cfbb4553ea8718107fc0423210dc964f9f4280604804ed2552fa4
RUN mkdir -p /opt/models \
    && /app/.venv/bin/python -c "import hashlib, urllib.request; host = 'media.' + 'githubusercontent.com'; path = '/media/opencv/opencv_zoo/${YUNET_COMMIT}/models/face_detection_yunet/face_detection_yunet_2023mar.onnx'; data = urllib.request.urlopen('https://' + host + path).read(); assert hashlib.sha256(data).hexdigest() == '${YUNET_SHA256}', 'YuNet SHA-256 mismatch'; open('/opt/models/yunet.onnx', 'wb').write(data)"

FROM python:3.12-slim-bookworm AS runtime

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    COMIXLAB_FACE_MODEL_PATH=/opt/models/yunet.onnx \
    COMIXLAB_FACE_MODEL_ID=opencv_zoo/face_detection_yunet_2023mar@f12e12798e8314f7c074a6656816c048dcc95b7a \
    PATH="/app/.venv/bin:$PATH"

RUN apt-get update && apt-get install -y --no-install-recommends ffmpeg=7:5.1.* && rm -rf /var/lib/apt/lists/* && ffmpeg -version | head -n 1

RUN addgroup --system --gid 10001 comixlab \
    && adduser --system --uid 10001 --ingroup comixlab --no-create-home comixlab

WORKDIR /app
COPY --from=builder --chown=comixlab:comixlab /app/.venv /app/.venv
COPY --from=builder /opt/models/yunet.onnx /opt/models/yunet.onnx
COPY --chown=comixlab:comixlab apps/__init__.py /app/apps/__init__.py
COPY --chown=comixlab:comixlab apps/worker /app/apps/worker
COPY --chown=comixlab:comixlab packages /app/packages

USER comixlab

CMD ["python", "-m", "apps.worker.main"]
